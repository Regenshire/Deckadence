"""Build a small optional scanner cache from Deckadence's existing local download.

Updated after card database refreshes or via python -m scanner.metadata. The hot path never
scans the raw export. Old or missing metadata supplies no evidence.
"""
import json
import logging
import os
from pathlib import Path
import tempfile


LOG = logging.getLogger(__name__)
VERSION = 1
FINISHES = ("nonfoil", "foil", "etched")


def _stamp(source):
    info = source.stat()
    return [info.st_size, info.st_mtime_ns]


def _paths():
    import paths
    return (Path(paths.SCRYFALL_DEFAULT_CARDS_PATH),
            Path(paths.DATA_ROOT_DIR) / "cache" / f"scanner-metadata-v{VERSION}.json")


def current(source, snapshot):
    try:
        # The metadata file is small relative to the full Scryfall export.
        data = json.loads(snapshot.read_bytes())
        return (data["version"] == VERSION and data["stamp"] == _stamp(source)
                and bool(data["records"]) and isinstance(data.get("unpublished"), list))
    except (OSError, KeyError, ValueError, TypeError):
        return False


def unpublished():
    """IDs with no usable reference yet. Obsolete snapshots never suppress a download."""
    source, snapshot = _paths()
    try:
        data = json.loads(snapshot.read_bytes())
        if data["version"] == VERSION and data["stamp"] == _stamp(source):
            return {key for key in data["unpublished"] if isinstance(key, str)}
    except (OSError, KeyError, TypeError, ValueError):
        pass
    return set()


def _aliases(row):
    names = set()
    for obj in [row, *(row.get("card_faces") or [])]:
        for field in ("printed_name", "flavor_name"):
            name = obj.get(field)
            if isinstance(name, str) and name.strip() and name != obj.get("name"):
                names.add(name.strip())
    return sorted(names)


def build(source, destination):
    """Stage the entire snapshot before atomically publishing it."""
    source, destination = Path(source), Path(destination)
    if destination.resolve() == source.resolve():
        raise ValueError("Metadata cache cannot replace its source")
    stamp = _stamp(source)
    records = {}
    artists = {}
    aliases = 0
    waiting = []
    with source.open("rb") as stream:
        for line in stream:
            if not line.strip():
                continue
            row = json.loads(line)
            sid = row["id"]
            if row.get("image_status") in ("missing", "placeholder"):
                waiting.append(sid)
            finishes = row.get("finishes") or []
            # Preserve uncertainty if new treatments appear in the input.
            mask = 0
            if isinstance(finishes, list) and all(f in FINISHES for f in finishes):
                mask = sum(1 << i for i, key in enumerate(FINISHES) if key in finishes)
            names = _aliases(row)
            # Early printings often have an illustration credit instead of a
            # collector number. Keep this optional review hint out of aliases.
            artist = row.get("artist")
            if (row.get("frame") in ("1993", "1997") and isinstance(artist, str)
                    and 0 < len(artist.strip()) <= 160):
                artists[sid] = artist.strip()
            if mask or names:
                records[sid] = [mask, *names] if names else mask
                aliases += len(names)
    if not records or stamp != _stamp(source):
        raise ValueError("Empty or changing metadata source")
    destination.parent.mkdir(parents=True, exist_ok=True)
    snapshot = {"version": VERSION, "stamp": stamp, "records": records, "artists": artists,
                "unpublished": waiting}
    with tempfile.NamedTemporaryFile(dir=destination.parent, mode="w", encoding="utf8", delete=False) as out:
        stage = Path(out.name)
        try:
            json.dump(snapshot, out, separators=(",", ":"), ensure_ascii=False)
            out.flush()
            os.fsync(out.fileno())
            out.close()
            stage.replace(destination)
        finally:
            out.close()
            stage.unlink(missing_ok=True)
    return {"printings": len(records), "aliases": aliases, "artists": len(artists),
            "bytes": destination.stat().st_size}


def load(source=None, snapshot=None, *, artists=None):
    if source is None or snapshot is None:
        source, snapshot = _paths()
    try:
        stamp = _stamp(Path(source))
        content = json.loads(Path(snapshot).read_bytes())
        if content["version"] != VERSION or content["stamp"] != stamp:
            return {}
        masks = [tuple(key for i, key in enumerate(FINISHES) if n & (1 << i)) for n in range(8)]
        plain = [(finishes, ()) for finishes in masks]
        records = content["records"]
        for key, item in records.items():
            if type(item) is int and 0 <= item < len(plain):
                records[key] = plain[item]
            elif (isinstance(item, list) and item and type(item[0]) is int
                  and 0 <= item[0] < len(masks) and all(isinstance(s, str) for s in item[1:])):
                records[key] = masks[item[0]], tuple(item[1:])
            else:
                return {}
        credits = content.get("artists")
        if artists is not None and isinstance(credits, dict):
            artists.update((key, name) for key, name in credits.items()
                           if isinstance(name, str) and 0 < len(name) <= 160)
        return records
    except FileNotFoundError:
        return {}
    except (OSError, KeyError, TypeError, ValueError, AttributeError) as exc:
        LOG.warning("Optional scanner metadata unavailable: %s", exc)
        return {}


if __name__ == "__main__":
    print(json.dumps(build(*_paths())))
