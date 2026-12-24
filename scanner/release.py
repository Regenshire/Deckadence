"""Stage official scanner weights and public reference vectors for PyInstaller."""

import json
import sqlite3
from contextlib import closing
from pathlib import Path

import numpy as np

from . import models
from . import references as refs
from .visual import Encoder


def _publish(source, target, database, kind, allowed):
    base = Encoder(source)
    # Read only public title/art features. Neither the SQLite file nor the
    # correction table is part of the installer or model archive.
    with closing(sqlite3.connect(refs.location(database).as_uri() + "?mode=ro", uri=True)) as db:
        extra = refs.extra_vectors(db, kind, base, allowed)
        details = {}
        if kind == models.ARTWORK:
            from .details import public_rows

            details = public_rows(db, allowed)
    if not extra and not details:
        return source
    keys = sorted(extra)
    with np.load(source, allow_pickle=False) as raw:
        data = {k: raw[k] for k in raw.files}
    if keys:
        data["ids"] = np.concatenate((base.ids, np.array(keys)))
        data["vectors"] = np.concatenate((base.vectors, np.array([extra[k] for k in keys])))
    if details:
        for uid, i in base.face_lookup.items():
            details.setdefault(uid, base.faces[i].tobytes())
        ids = sorted(details)
        data["printing_ids"] = np.array(ids, dtype="S36")
        data["printing_v1"] = np.frombuffer(b"".join(details[k] for k in ids), np.uint8).reshape(
            len(ids), -1
        )
    np.savez_compressed(target, **data)
    check = Encoder(target)
    if (
        check.fingerprint != base.fingerprint
        or len(check.lookup) != len(base.lookup) + len(keys)
        or (details and len(check.face_lookup) != len(details))
    ):
        raise ValueError("Scanner reference export failed verification")
    print(f"{kind} includes {len(keys):,} additional public references.", flush=True)
    return target


def package_files(root, staging):
    from .artwork import SID

    root, staging = Path(root), Path(staging)
    staging.mkdir(parents=True, exist_ok=True)
    database = root / "cards.db"
    allowed = {}
    if refs.location(database).is_file() and database.is_file():
        cards, titles = refs.library(database, public=SID)
        allowed = {models.ARTWORK: cards, models.TITLES: titles}
    entries, hashes = [], {}
    for dest, filename, flag in models.release_files():
        kind = Path(dest).name
        source = Path(filename)
        if kind in allowed:
            source = _publish(source, staging / kind, database, kind, allowed[kind])
        hashes[kind] = models.digest(source)
        entries.append((dest, str(source), flag))
    manifest = staging / models.MANIFEST
    manifest.write_text(json.dumps(hashes, sort_keys=True, indent=2) + "\n", encoding="utf8")
    entries.append((f"{models.BUNDLE_DIR}/{models.MANIFEST}", str(manifest), "DATA"))
    return entries
