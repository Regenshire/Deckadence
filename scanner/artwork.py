"""Incremental illustration updates. Camera photos never enter this pipeline."""

import re
from datetime import date, timedelta
from pathlib import Path

import requests

from . import metadata
from . import references as refs
from .models import ARTWORK, TITLES
from .samples import PATTERN, patch

SID = re.compile(r"[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}", re.I)


def cache_files(wanted):
    from paths import CHAOS_IMAGE_CACHE_DIR

    folder = Path(CHAOS_IMAGE_CACHE_DIR)
    if not wanted or not folder.is_dir():
        return {}
    files = {}
    for path in folder.iterdir():
        uid = path.name[:36]
        if uid in wanted and PATTERN.fullmatch(path.name):
            files.setdefault(uid, []).append(path)
    return files


def sample(source):
    import numpy as np
    from PIL import Image

    from .details import signature

    art = patch(source)
    if art is None:
        return None
    try:
        with Image.open(source) as image:
            image.draft("L", (240, 335))
            return art, signature(np.asarray(image.convert("L")))
    except (OSError, ValueError, Image.DecompressionBombError):
        return None


def fetch(job, session, uid, sid):
    try:
        cached = job.cache_image(uid, sid, session)
    except requests.HTTPError as exc:
        if exc.response is not None and exc.response.status_code == 404:
            return None
        raise
    return sample(cached["absolute_path"]) if cached else None


def plan(database, cards, previous=None):
    model = refs.combined(database, ARTWORK)
    missing = cards.keys() - model.lookup.keys()
    waiting = metadata.unpublished()
    available = {
        uid for uid in missing if SID.fullmatch(cards[uid][0] or "") and cards[uid][0] not in waiting
    }
    # First import: avoid scheduling the whole historical library. Subsequent
    # refreshes also catch newly added promos and backfilled sets of any age.
    since = (date.today() - timedelta(days=90)).isoformat()
    new = {uid for uid in available if cards[uid][1] >= since or (previous and uid not in previous)}
    if refs.location(database).is_file():
        with refs.store(database) as db:
            new.update(uid for (uid,) in db.execute("SELECT uid FROM pending") if uid in available)
    return missing, available, new


def rebuild(database, cards, names):
    """Drop obsolete entries. Preserve downloaded vectors that have no local original."""
    from .models import model_path
    from .visual import load_model

    with refs.store(database) as db:
        for kind, keys in ((TITLES, names), (ARTWORK, cards)):
            base = load_model(model_path(kind))
            current = kind + base.fingerprint
            stale = [
                (saved, key)
                for saved, key in db.execute(
                    "SELECT kind,key FROM vectors WHERE kind LIKE ?", (kind + "%",)
                )
                if saved != current or key not in keys or key in base.lookup
            ]
            db.executemany("DELETE FROM vectors WHERE kind=? AND key=?", stale)
        db.execute("REINDEX")
    refs.combined.cache_clear()


def index_art(job, database, cards, mode, previous):
    from .models import model_path
    from .visual import load_model

    job.report(message="Checking cached artwork…")
    missing, available, new = plan(database, cards, previous)
    with refs.store(database) as db:
        db.execute("DELETE FROM pending")
        # Include delayed art even for an older set. Recheck it when the local
        # card export changes instead of learning a shared placeholder image.
        pending = new | (missing - available)
        db.executemany("INSERT INTO pending VALUES (?)", ((uid,) for uid in pending))
    wanted = cards.keys() - load_model(model_path(ARTWORK)).lookup.keys() if mode == "rebuild" else missing
    local = cache_files(wanted - (missing - available))
    remote = available if mode == "history" else new if mode != "rebuild" else set()
    batch = {}

    def flush():
        if batch:
            refs.encode(database, ARTWORK, batch)
            batch.clear()
            refs.combined.cache_clear()

    job.report(message="Indexing cached artwork…", total=len(local))
    for i, (uid, paths) in enumerate(local.items(), 1):
        if job.stop.is_set():
            break
        # A damaged file at one quality should not hide another usable copy.
        for path in sorted(paths, reverse=True):
            local_sample = sample(path)
            if local_sample is not None:
                batch[uid] = local_sample
                remote.discard(uid)
                break
        if len(batch) >= 64:
            refs.encode(database, ARTWORK, batch)
            batch.clear()
        if i % 512 == 0:
            refs.combined.cache_clear()
        job.report(processed=i)
    flush()
    refs.combined.cache_clear()
    if not remote or job.stop.is_set():
        return
    job.report(message="Downloading missing artwork from Scryfall…", processed=0, total=len(remote))
    with requests.Session() as session:
        failed = 0
        try:
            for i, uid in enumerate(
                sorted(remote, key=lambda u: (u in new, cards[u][1], u), reverse=True), 1
            ):
                if job.stop.wait(0.15):
                    break
                remote_sample = fetch(job, session, uid, cards[uid][0])
                if remote_sample is None:
                    failed += 1
                else:
                    batch[uid] = remote_sample
                if len(batch) >= 24:
                    flush()
                job.report(processed=i, failed=failed)
        finally:
            flush()
