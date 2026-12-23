"""Local staging for a single camera batch. No access to the user's catalogue."""
from contextlib import closing, contextmanager
from functools import partial
import json
from pathlib import Path
import sqlite3

import cv2 as cv
import numpy as np

from .camera import HEIGHT, WIDTH
from .finish import finish_evidence
from .tracking import CaptureTracker, Event


def _decode(data):
    """One damaged or partial view must not prevent use of the other."""
    if not data:
        return None
    try:
        image = cv.imdecode(np.frombuffer(data, np.uint8), cv.IMREAD_COLOR)
    except (cv.error, TypeError, ValueError):
        return None
    if image is None or image.shape != (HEIGHT, WIDTH, 3):
        return None
    return image


class _CaptureWriter:
    """Connection scoped to the intake thread. Each event has its own transaction."""

    def __init__(self, db):
        self.db = db

    @property
    def locked_id(self):
        return self.db.execute("SELECT locked_id FROM batch WHERE id=1").fetchone()[0]

    def is_undone(self, capture_id):
        return self.db.execute(
            "SELECT 1 FROM captures WHERE capture_id=? AND status='undone'", (capture_id,)
        ).fetchone() is not None

    def release(self, capture_id):
        with self.db as db:
            db.execute("UPDATE batch SET locked_id=NULL WHERE locked_id=?", (capture_id,))

    def stage(self, event):
        if event.state != "captured" or not event.capture_id or event.crop is None:
            raise ValueError("Expected a complete capture")

        def encode(crop):
            ok, encoded = cv.imencode(".jpg", crop, [cv.IMWRITE_JPEG_QUALITY, 96])
            if not ok:
                raise OSError("Crop encoding failed")
            return encoded.tobytes()

        encoded = encode(event.crop)
        alternate = encode(event.alternate) if event.alternate is not None else None
        with self.db as db:
            changed = db.execute(
                "INSERT INTO captures(capture_id,crop,alternate) VALUES (?,?,?) ON CONFLICT(capture_id) DO NOTHING",
                (event.capture_id, encoded, alternate),
            ).rowcount
            if changed:
                db.execute("UPDATE batch SET locked_id=? WHERE id=1", (event.capture_id,))
            return bool(changed)


class Batch:
    """Use one dedicated SQLite file per batch, one capture owner and one OCR worker.

    A crash before the result transaction leaves the capture pending. A duplicate
    acknowledgement or a late OCR completion never recreates an undone capture.
    """

    def __init__(self, path):
        self.path = Path(path).resolve()
        if not self.path.name.endswith(".scan.sqlite3"):
            raise ValueError("Use a dedicated .scan.sqlite3 file")
        with self._connect() as db:
            tables = {row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            if tables and tables != {"batch", "captures"}:
                raise ValueError("Unexpected database contents")
            db.execute("PRAGMA journal_mode=WAL")
            db.executescript("""
                CREATE TABLE IF NOT EXISTS batch (
                    id INTEGER PRIMARY KEY CHECK(id=1),
                    locked_id TEXT
                );
                INSERT OR IGNORE INTO batch(id) VALUES(1);
                CREATE TABLE IF NOT EXISTS captures (
                    sequence INTEGER PRIMARY KEY,
                    capture_id TEXT NOT NULL UNIQUE,
                    crop BLOB,
                    alternate BLOB,
                    status TEXT NOT NULL DEFAULT 'pending',
                    result TEXT,
                    error TEXT
                );
                CREATE INDEX IF NOT EXISTS by_state ON captures(status,sequence);
            """)
            columns = {row[1] for row in db.execute("PRAGMA table_info(captures)")}
            if "alternate" not in columns:
                db.execute("ALTER TABLE captures ADD COLUMN alternate BLOB")

    def _connect(self, *, timeout=.25):
        # Short transactions only. Never hold a writer while inferring or encoding.
        return closing(sqlite3.connect(self.path, timeout=timeout))

    @contextmanager
    def capture_owner(self):
        """Serialize buffered producers without blocking OCR, undo or queue reads.

        A separate, empty SQLite file provides an OS lock on both Windows and
        Unix. Its existence never indicates ownership. Leave it in place so
        another process cannot acquire a different file during a handoff.
        """
        path = self.path.with_name(self.path.name + ".capture")
        if path.is_symlink():
            raise ValueError("Expected a local scanner lock file")
        with closing(sqlite3.connect(path, timeout=0)) as lock:
            try:
                lock.execute("BEGIN EXCLUSIVE")
            except sqlite3.OperationalError as exc:
                if getattr(exc, "sqlite_errorcode", None) in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED):
                    raise BlockingIOError("A scanner is still saving this batch. Retry after it closes.") from exc
                raise
            # No writes to the lock file. Closing releases the OS lock even
            # after a crash. Read the held ID only after the old owner drains.
            yield self.locked_id

    @contextmanager
    def writer(self, *, timeout=.25):
        """Hold a connection during capture, never a transaction across frames."""
        with self._connect(timeout=timeout) as db:
            # A queued cue must follow the durable commit. Give the background
            # worker first chance to checkpoint at its normal interval. Keep a
            # finite fallback on this connection even when OCR is offline.
            db.execute("PRAGMA synchronous=FULL")
            db.execute("PRAGMA wal_autocheckpoint=4096")
            yield _CaptureWriter(db)

    @property
    def locked_id(self):
        with self._connect() as db:
            return _CaptureWriter(db).locked_id

    def release(self, capture_id):
        with self.writer() as writer:
            writer.release(capture_id)

    def stage(self, event):
        with self.writer() as writer:
            return writer.stage(event)

    def is_undone(self, capture_id):
        with self._connect() as db:
            return _CaptureWriter(db).is_undone(capture_id)

    def undo(self, capture_id):
        # Keep the tombstone and camera lock while the card remains in sight.
        with self._connect() as db, db:
            return db.execute("""
                UPDATE captures SET status='undone',crop=NULL,alternate=NULL,result=NULL,error=NULL
                WHERE capture_id=? AND status!='undone'
            """, (capture_id,)).rowcount == 1

    def retry(self, capture_id):
        with self._connect() as db, db:
            return db.execute("""
                UPDATE captures SET status='pending',error=NULL
                WHERE capture_id=? AND status='failed'
            """, (capture_id,)).rowcount == 1

    def choose_printing(self, capture_id, card_uuid, *, expected_uuid):
        """Confirm or correct a price suggestion without changing the physical count.

        expected_uuid is the first candidate the caller saw. A stale editor, a
        duplicate callback or a late worker cannot overwrite a newer selection.
        """
        with self._connect() as db, db:
            stored = db.execute("""
                SELECT result FROM captures WHERE capture_id=? AND status IN ('provisional','confirmed')
            """, (capture_id,)).fetchone()
            if not stored:
                return False
            result = json.loads(stored[0])
            rows = result["candidates"]
            if (not result.get("price_comparison") or not rows or
                    rows[0]["card_uuid"] != expected_uuid or
                    not any(row["card_uuid"] == card_uuid and not row["conflicts"] for row in rows)):
                return False
            result.setdefault("provisional_card_uuid", rows[0]["card_uuid"])
            rows.sort(key=lambda row: row["card_uuid"] != card_uuid)
            result.update(status="confirmed", reason="user_selection")
            # These legacy footers have no finish separator. Use only the newly
            # selected printing's allowed finishes, never the comparison price.
            result["finish"] = finish_evidence(result, None)
            payload = json.dumps(result, ensure_ascii=False, allow_nan=False)
            return db.execute("""
                UPDATE captures SET status='confirmed',result=?
                WHERE capture_id=? AND result=? AND status IN ('provisional','confirmed')
            """, (payload, capture_id, stored[0])).rowcount == 1

    def counts(self):
        """Count durable physical presentations without reading crops or OCR payloads."""
        with self._connect() as db:
            return dict(db.execute("""
                SELECT status,COUNT(*) FROM captures WHERE status!='undone' GROUP BY status
            """))

    def retry_failed(self):
        """Schedule one retry per currently failed item. Never reactivate undone rows."""
        with self._connect() as db, db:
            return db.execute("""
                UPDATE captures SET status='pending',error=NULL WHERE status='failed'
            """).rowcount

    def results(self, *, after=0, limit=100, status=None):
        query = """
            SELECT sequence,capture_id,status,result,error FROM captures
            WHERE status!='undone' AND sequence>?
        """
        params = [after]
        if status is not None:
            query += " AND status=?"
            params.append(status)
        params.append(max(1, min(500, limit)))
        with self._connect() as db:
            rows = db.execute(query + " ORDER BY sequence LIMIT ?", params)
            return [dict(sequence=seq, capture_id=cid, status=status,
                         result=json.loads(data) if data else None, error=error)
                    for seq, cid, status, data, error in rows]

    @contextmanager
    def worker(self, reader):
        """Keep the worker connection open across items, without pinning a WAL reader.

        Short camera writes can otherwise starve an OCR completion. Allow the
        background writer to wait longer than intake, retaining its computed
        result while SQLite retries. The connection stays on the worker thread.
        """
        with self._connect(timeout=3.) as db:
            yield partial(self._process_next, db, reader)

    def process_next(self, reader):
        with self.worker(reader) as step:
            return step()

    @staticmethod
    def _process_next(db, reader):
        """Finish the read before inference. A failed item never stalls its neighbors."""
        item = db.execute("""
            SELECT capture_id,crop,alternate FROM captures WHERE status='pending'
            ORDER BY sequence LIMIT 1
        """).fetchone()
        if item is None:
            return False
        uid, data, backup = item
        replacement = None
        try:
            crop = _decode(data)
            other = _decode(backup)
            if crop is None:
                if other is None:
                    raise ValueError("No readable stored view")
                result = dict(reader.identify(other), recovered_from="damaged_primary")
                replacement = backup
            elif other is not None and hasattr(reader, "identify_pair"):
                result = reader.identify_pair(crop, other)
            else:
                result = reader.identify(crop)
            status = {"matched": "identified", "provisional": "provisional"}.get(result["status"], "review")
            payload, error = json.dumps(result, ensure_ascii=False, allow_nan=False), None
        except Exception as exc:
            status, payload, error = "failed", None, type(exc).__name__
            replacement = None
        with db:
            db.execute("""
                UPDATE captures SET status=?,result=?,error=?,crop=COALESCE(?,crop),
                    alternate=CASE WHEN ? IS NULL THEN NULL ELSE alternate END
                WHERE capture_id=? AND status='pending'
            """, (status, payload, error, replacement, error, uid))
        return True


def _observe(tracker, frame, timestamp_ms):
    previous = tracker.locked_id
    event = tracker.feed(frame, timestamp_ms)
    if event.state != "captured" and previous and tracker.locked_id is None:
        return Event("release", previous)
    return event


def _commit(writer, event):
    if event.state == "captured":
        if writer.stage(event) is False and writer.is_undone(event.capture_id):
            # The first attempt committed but lost its acknowledgement. An
            # intervening undo takes precedence over a late success cue.
            return Event("undone", event.capture_id)
        return Event("queued", event.capture_id)
    if event.state != "release":
        raise ValueError("Expected a capture or release")
    writer.release(event.capture_id)
    return Event("released", event.capture_id)


class Intake:
    """Capture can proceed while the recognition worker is busy.

    A 'queued' event is the only success cue. A save failure pauses intake until
    retry_save acknowledges the original ID. The next preview frame cannot silently
    replace an unsaved crop.
    """

    def __init__(self, batch, detector, policy=None):
        self.batch = batch
        self.tracker = CaptureTracker(detector, policy, locked_id=batch.locked_id)
        self._unsaved = None

    def retry_save(self):
        if self._unsaved is None:
            return Event("idle")
        event = self._unsaved
        try:
            receipt = _commit(self.batch, event)
            reply = Event("ready") if receipt.state == "released" else receipt
        except (OSError, sqlite3.Error, cv.error):
            return Event("save_failed", event.capture_id)
        self._unsaved = None
        return reply

    def feed(self, frame, timestamp_ms):
        if self._unsaved is not None:
            return Event("save_failed", self._unsaved.capture_id)
        event = _observe(self.tracker, frame, timestamp_ms)
        if event.state not in ("captured", "release"):
            return event
        self._unsaved = event
        return self.retry_save()
