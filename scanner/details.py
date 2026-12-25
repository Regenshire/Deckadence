"""Small, printable-face descriptors. No camera photos are written here."""

import sqlite3
from contextlib import closing
from functools import lru_cache

import cv2 as cv
import numpy as np

from . import references

# Normalized locations of whole face, expansion symbol, collector line,
# lower-left stamp, copyright, name and promo stamp in the art.
REGIONS = (
    (0, 0, 1, 1, 20, 28),
    (0.77, 0.535, 0.955, 0.635, 18, 14),
    (0.035, 0.887, 0.34, 0.973, 52, 20),
    (0.028, 0.911, 0.112, 0.978, 12, 12),
    (0.54, 0.913, 0.952, 0.96, 34, 6),
    (0.075, 0.046, 0.72, 0.104, 36, 6),
    (0.79, 0.415, 0.92, 0.515, 18, 18),
)
SIZES = [w * h for *_, w, h in REGIONS]
LENGTH = sum(SIZES) // 2


def _rect(image, region):
    h, w = image.shape[:2]
    left, top, right, bottom = region[:4]
    return round(left * w), round(top * h), round(right * w), round(bottom * h)


def signature(gray):
    if min(gray.shape[:2]) < 100:
        return None
    raw = np.empty(2 * LENGTH, np.uint8)
    offset = 0
    for region, size in zip(REGIONS, SIZES):
        x, y, r, b = _rect(gray, region)
        small = cv.resize(gray[y:b, x:r], region[4:], interpolation=cv.INTER_AREA)
        raw[offset : offset + size] = small.ravel()
        offset += size
    return ((raw[::2] & 240) | (raw[1::2] >> 4)).tobytes()


def unpack(values):
    x = np.frombuffer(b"".join(values), np.uint8).reshape(-1, LENGTH)
    features = np.empty((len(x), 2 * LENGTH), np.uint8)
    features[:, ::2] = (x & 240) + 8
    features[:, 1::2] = ((x & 15) << 4) + 8
    return np.split(features, np.cumsum(SIZES)[:-1], axis=1)


def public_rows(db, allowed):
    if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='printing_v1'").fetchone():
        return {}
    return {
        uid: blob
        for uid, blob in db.execute("SELECT uid,descriptor FROM printing_v1")
        if uid in allowed and isinstance(blob, bytes) and len(blob) == LENGTH
    }


def lookup(database, model, ids):
    """Only read printing descriptors for the names shortlisted by the AI."""
    found = {uid: model.faces[model.face_lookup[uid]].tobytes() for uid in ids if uid in model.face_lookup}
    remaining = [uid for uid in ids if uid not in found]
    if not remaining:
        return found
    path = references.location(database)
    try:
        # A scan can verify the same name against several candidate outlines.
        # Reuse only public reference bytes, keyed by database revision.
        stat = path.stat()
        found.update(_local_rows(path, tuple(remaining), stat.st_mtime_ns, stat.st_size))
    except (OSError, sqlite3.Error):
        pass  # Never cache a failed/busy read or block the camera on a missing supplement.
    return found


@lru_cache(maxsize=48)
def _local_rows(path, ids, modified, size):
    rows = {}
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=0.05)) as db:
        for start in range(0, len(ids), 500):
            batch = ids[start : start + 500]
            result = db.execute(
                "SELECT uid,descriptor FROM printing_v1 WHERE uid IN ("
                + ",".join("?" for _ in batch)
                + ")",
                batch,
            )
            rows.update((key, value) for key, value in result
                        if isinstance(value, bytes) and len(value) == LENGTH)
    return rows
