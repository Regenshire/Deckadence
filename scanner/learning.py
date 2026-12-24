"""Local corrections. Only quantized visual features survive a batch."""

import sqlite3
from contextlib import closing
from pathlib import Path

from . import references as refs


def _enabled(db):
    row = db.execute("SELECT value FROM settings WHERE key='learning'").fetchone()
    return row is None or row[0] == "1"


def _pack(rows):
    if (
        not isinstance(rows, list)
        or len(rows) != 4
        or any(
            not isinstance(row, list)
            or len(row) != 128
            or any(type(n) is not int or abs(n) > 127 for n in row)
            for row in rows
        )
    ):
        raise ValueError("Invalid correction.")
    norms = [sum(n * n for n in row) for row in rows]
    if any(n and not 120**2 <= n <= 134**2 for n in norms):
        raise ValueError("Invalid correction.")
    return bytes(n % 256 for row in rows for n in row) if any(norms) else None


def remember(database, items):
    if not isinstance(items, list) or not 1 <= len(items) <= 64:
        raise ValueError("Invalid correction batch.")
    examples = {}
    with closing(sqlite3.connect(Path(database).resolve().as_uri() + "?mode=ro", uri=True)) as db:
        for item in items:
            if not isinstance(item, dict) or not all(
                isinstance(item.get(k), str) for k in ("entry", "uid")
            ):
                raise ValueError("Invalid correction.")
            uid = item["uid"]
            if not db.execute(
                """SELECT 1 FROM catalogue_entries
                                  WHERE entry_id=? AND card_uuid=? AND removed=0""",
                (item["entry"], uid),
            ).fetchone():
                continue
            vector = _pack(item.get("features"))
            if vector:
                examples[uid] = vector
    with refs.store(database) as db:
        db.execute("BEGIN IMMEDIATE")
        if not _enabled(db):
            return 0
        model = refs.combined(Path(database), refs.ARTWORK)
        if not model:
            return 0
        db.executemany(
            "INSERT OR REPLACE INTO corrections VALUES (?,?,?)",
            ((uid, blob, model.fingerprint) for uid, blob in examples.items()),
        )
    return len(examples)


def match(database, appearance):
    import numpy as np

    if not appearance or not refs.location(database).is_file():
        return None
    with refs.store(database) as db:
        if not _enabled(db):
            return None
        model = refs.combined(Path(database), refs.ARTWORK)
        if not model:
            return None
        rows = [
            (uid, vec)
            for uid, vec in db.execute(
                "SELECT uid, features FROM corrections WHERE encoder=?", (model.fingerprint,)
            )
            if isinstance(vec, bytes) and len(vec) == 512
        ]
    if not rows:
        return None
    bank = np.frombuffer(b"".join(vec for uid, vec in rows), dtype=np.int8).reshape(-1, 128)
    scores = (bank.astype(np.float32) @ np.float32(appearance).T).reshape(len(rows), -1).max(1) / 127**2
    top = int(scores.argmax())
    if scores[top] < 0.94 or (len(rows) > 1 and scores[top] - np.partition(scores, -2)[-2] < 0.06):
        return None
    return rows[top][0]


def clear(database):
    with refs.store(database) as db:
        db.execute("PRAGMA secure_delete=ON")
        db.execute("DELETE FROM corrections")
