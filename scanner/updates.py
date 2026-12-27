"""One resumable scanner update per app. Never modify the card library or release models."""

import logging
import threading
from datetime import datetime, timezone
from pathlib import Path

from . import references as refs
from .models import ARTWORK, TITLES

LOG = logging.getLogger(__name__)


class Updater:
    def __init__(self, cache_image=None):
        # Installed by the host app so background jobs use its card image cache.
        self.cache_image = cache_image
        self.lock = threading.RLock()
        self.worker = None
        self.stop = threading.Event()
        self.progress = dict(running=False, message="", processed=0, total=0, failed=0)
        self.counts = None
        self.refreshing = False

    def status(self, database):
        database = Path(database)
        options = refs.options(database)
        learned = 0
        if refs.location(database).is_file():
            with refs.store(database) as db:
                learned = db.execute("SELECT COUNT(*) FROM corrections").fetchone()[0]
        with self.lock:
            if not self.refreshing and not self.busy() and self.counts is None:
                self.counts = self._counts(database)
            return dict(
                **options, learned=learned, counts=self.counts, refreshing=self.refreshing, **self.progress
            )

    @staticmethod
    def _counts(database):
        import sqlite3

        from . import models
        from .reader_runtime import ensure_reader

        try:
            ensure_reader()
            from . import artwork

            if not all(models.model_path(k).is_file() for k in models.SOURCES):
                raise ImportError("Missing models")
            art, titles = (refs.combined(database, k) for k in (ARTWORK, TITLES))
            if not art or not titles:
                raise ImportError("Missing references")
        except (ImportError, OSError):
            return dict(ready=False, reason="Install the Deckadence scanner models and dependencies.")
        try:
            cards, names = refs.library(database)
        except sqlite3.OperationalError:
            cards = {}
        if not cards:
            return dict(ready=False, reason="Refresh the card database to start scanning.")
        missing, available, new = artwork.plan(database, cards)
        local = artwork.cache_files(available)
        return dict(
            ready=True,
            artwork=len(art.ids),
            titles=len(titles.ids),
            new=len(new.union(local)),
            older=len(available.difference(new, local)),
            awaitingArt=len(missing - available),
            missingTitles=len(names.difference(titles.lookup)),
        )

    def configure(self, database, key, enabled):
        with self.lock:
            refs.setting(database, key, "1" if enabled else "0")
            if key == "automatic" and not enabled and self.busy() and self.mode == "auto":
                self.cancel()

    def cancel(self):
        with self.lock:
            if self.busy():
                self.stop.set()
                self.report(message="Stopping after the current operation…")

    def report(self, **values):
        with self.lock:
            self.progress.update(values)

    def busy(self):
        with self.lock:
            return self.progress["running"]

    def before_refresh(self, database):
        """Capture the previous printing IDs before the import replaces them."""
        import sqlite3
        from contextlib import closing

        with self.lock:
            self.refreshing = True
            self.stop.set()
            previous = self.worker
        if previous and previous.is_alive():
            previous.join()
        try:
            with closing(sqlite3.connect(Path(database).resolve().as_uri() + "?mode=ro", uri=True)) as db:
                return {r[0] for r in db.execute("SELECT card_uuid FROM chaos_cards")}
        except sqlite3.Error:
            LOG.info("No previous scanner library", exc_info=True)
            return set()

    def after_refresh(self, database, previous):
        try:
            from . import live

            live.invalidate()
            if previous:
                # Retain new printings across opt-out, cancellation and application restarts.
                import sqlite3
                from contextlib import closing

                with closing(
                    sqlite3.connect(Path(database).resolve().as_uri() + "?mode=ro", uri=True)
                ) as db:
                    added = {
                        uid
                        for (uid,) in db.execute("SELECT card_uuid FROM chaos_cards")
                        if uid not in previous
                    }
                if added:
                    with refs.store(database) as index:
                        index.executemany(
                            "INSERT OR IGNORE INTO pending VALUES (?)", ((uid,) for uid in added)
                        )
            with self.lock:
                self.counts = None
                self.refreshing = False
                if refs.options(database)["automatic"]:
                    self.start(database, mode="auto", previous=previous)
                else:
                    self.report(message="Card library refreshed. Automatic scanner updates are off.")
        except Exception:
            self.refreshing = False
            LOG.exception("Could not schedule the scanner update")
            self.report(message="Scanner update unavailable. Try Update scanner database.")

    def start(self, database, mode="update", previous=None):
        with self.lock:
            if self.busy() or self.refreshing:
                return False
            self.mode = mode
            self.stop.clear()
            self.report(running=True, message="Checking card library…", processed=0, total=0, failed=0)
            self.worker = threading.Thread(
                target=self._run, args=(Path(database), mode, previous), name="scanner-update", daemon=True
            )
            try:
                self.worker.start()
            except Exception:
                self.report(running=False, message="Could not start scanner update.")
                raise
            return True

    def _run(self, database, mode, previous):
        try:
            import requests

            from . import artwork, live, metadata

            source, snapshot = metadata._paths()
            stale = False
            if source.is_file() and (mode == "rebuild" or not metadata.current(source, snapshot)):
                self.report(message="Updating printing details…")
                try:
                    metadata.build(source, snapshot)
                except (OSError, KeyError, ValueError, TypeError):
                    LOG.warning("Optional scanner printing details unavailable", exc_info=True)
                    stale = True
            live.invalidate()
            cards, names = refs.library(database)
            if not cards:
                self.report(message="Refresh the card database first.")
                return
            if not all(refs.combined(database, kind) for kind in (ARTWORK, TITLES)):
                self.report(message="Scanner models unavailable. Check the Deckadence installation.")
                return
            if mode == "rebuild":
                artwork.rebuild(database, cards, names)
            self.report(message="Adding title references…")
            refs.index_titles(database, names, mode == "rebuild", self.stop)
            if not self.stop.is_set():
                try:
                    artwork.index_art(self, database, cards, mode, previous)
                except requests.RequestException:
                    LOG.warning("Scanner artwork download interrupted", exc_info=True)
                    self.report(
                        message="Scryfall unavailable. Completed references were saved. Retry later."
                    )
                    return
            if self.stop.is_set():
                self.report(message="Stopped. Completed references are ready to use.")
                return
            refs.setting(database, "updated", datetime.now(timezone.utc).isoformat(timespec="seconds"))
            failed = self.progress["failed"]
            message = "Scanner database updated."
            if failed:
                message += f" {failed:,} images unavailable. Retry later."
            if stale:
                message += " Refresh card data to retry printing details."
            self.report(message=message)
        except Exception:
            LOG.exception("Scanner update failed")
            self.report(message="Update failed. Check the application log and retry.")
        finally:
            refs.combined.cache_clear()
            with self.lock:
                self.counts = None
                self.report(running=False)


updater = Updater()
