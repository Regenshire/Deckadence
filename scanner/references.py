"""Local supplements to immutable, release-verified Deckadence encoders."""

import logging
import sqlite3
from contextlib import closing, contextmanager
from copy import copy
from functools import lru_cache
from pathlib import Path

from .models import ARTWORK, TITLES, model_path

LOG = logging.getLogger(__name__)


def location(database):
    return Path(database).resolve().parent / "data" / "scanner" / "deckadence-index-v1.sqlite3"


@contextmanager
def store(database):
    path = location(database)
    path.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(path, timeout=10)) as db, db:
        db.executescript("""
            CREATE TABLE IF NOT EXISTS vectors(
                kind TEXT, key TEXT, vector BLOB NOT NULL, PRIMARY KEY(kind, key));
            CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value TEXT);
            CREATE TABLE IF NOT EXISTS pending(uid TEXT PRIMARY KEY);
            CREATE TABLE IF NOT EXISTS printing_v1(uid TEXT PRIMARY KEY, descriptor BLOB NOT NULL);
            CREATE TABLE IF NOT EXISTS corrections(uid TEXT PRIMARY KEY, features BLOB NOT NULL, encoder TEXT);
        """)
        yield db


def options(database):
    values = {"automatic": "1", "learning": "1", "updated": ""}
    if location(database).is_file():
        with store(database) as db:
            values.update(db.execute("SELECT key, value FROM settings"))
    return dict(
        automatic=values["automatic"] == "1", learning=values["learning"] == "1", updated=values["updated"]
    )


def setting(database, key, value):
    with store(database) as db:
        db.execute("INSERT OR REPLACE INTO settings VALUES (?,?)", (key, value))


def library(database, *, public=None):
    """Match PrintingIndex's paper, front-face and Scryfall deduplication rules."""
    from .retrieval import _digital, _printings

    with closing(sqlite3.connect(Path(database).resolve().as_uri() + "?mode=ro", uri=True)) as db:
        latest = {}
        if "release_date" in {r[1] for r in db.execute("PRAGMA table_info(sets)")}:
            latest = dict(db.execute("SELECT set_code,release_date FROM sets"))
        cards = {}
        for row in _printings(db):
            uid, name, code, _, _, front, _, sid, _, _, games = row[:11]
            if public is not None and not public.fullmatch(sid or ""):
                continue
            if uid and name and not _digital(games) and (front or (sid or uid) not in cards):
                cards[sid or uid] = uid, name, sid, latest.get(code) or ""
    titles = {n for _, name, _, _ in cards.values() for n in name.split(" // ") if 3 <= len(n) <= 70}
    return {uid: (sid, date) for uid, _, sid, date in cards.values()}, titles


def extra_vectors(db, kind, base, allowed=None):
    import numpy as np

    extra = {}
    for key, blob in db.execute("SELECT key, vector FROM vectors WHERE kind=?", (kind + base.fingerprint,)):
        if key in base.lookup or (allowed is not None and key not in allowed):
            continue
        if not isinstance(blob, bytes) or len(blob) != base.vectors.shape[1] * 4:
            continue
        v = np.frombuffer(blob, dtype="<f4")
        if np.isfinite(v).all() and 0.98 < v @ v < 1.02:
            extra[key] = v
    return extra


@lru_cache(maxsize=2)
def combined(database, kind):
    """Publish a new immutable view. In-flight reads can finish with the previous view."""
    import numpy as np

    from .visual import load_model

    base = load_model(model_path(kind))
    if not base or not location(database).is_file():
        return base
    try:
        with store(database) as db:
            extra = extra_vectors(db, kind, base)
        if not extra:
            return base
        keys, vectors = list(extra), list(extra.values())
        model = copy(base)
        model.ids = np.concatenate((base.ids, np.array(keys)))
        model.vectors = np.concatenate((base.vectors, np.asarray(vectors)))
        model.lookup = {**base.lookup, **{key: i for i, key in enumerate(keys, len(base.ids))}}
        return model
    except (OSError, sqlite3.Error, ValueError):
        LOG.exception("Using the bundled scanner references")
        return base


def encode(database, kind, samples):
    """Persist one batch, with no images or network weights in the local index."""
    from .visual import load_model

    if not samples:
        return
    model = load_model(model_path(kind))
    # New artwork samples carry a compact face descriptor alongside the illustration.
    descriptors = {}
    if kind == ARTWORK:
        descriptors = {uid: s[1] for uid, s in samples.items() if isinstance(s, tuple) and s[1]}
        samples = {uid: s[0] if isinstance(s, tuple) else s for uid, s in samples.items()}
    vectors = model.encode(list(samples.values())).astype("<f4")
    with store(database) as db:
        db.executemany(
            "INSERT OR REPLACE INTO vectors VALUES (?,?,?)",
            ((kind + model.fingerprint, key, v.tobytes()) for key, v in zip(samples, vectors)),
        )
        if kind == ARTWORK:
            db.executemany("INSERT OR REPLACE INTO printing_v1 VALUES (?,?)", descriptors.items())
            db.executemany("DELETE FROM pending WHERE uid=?", ((uid,) for uid in samples))


def index_titles(database, names, rebuild, stopped):
    from PIL import ImageFont

    from paths import BUNDLE_BASE_DIR

    from .samples import title_patch
    from .visual import load_model

    font = ImageFont.truetype(str(Path(BUNDLE_BASE_DIR) / "static/fonts/BelerenProxy-Bold.ttf"), 36)
    model = load_model(model_path(TITLES)) if rebuild else combined(database, TITLES)
    batch = {}
    for name in sorted(names.difference(model.lookup)):
        if stopped.is_set():
            break
        tile = title_patch(font, name)
        if tile is not None:
            batch[name] = tile
        if len(batch) == 64:
            encode(database, TITLES, batch)
            batch.clear()
    encode(database, TITLES, batch)
    combined.cache_clear()
