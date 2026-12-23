"""Offline scanner checks against a local Deckadence snapshot, without catalogue writes."""
import argparse
from collections import Counter
from contextlib import closing
from functools import lru_cache
import json
from pathlib import Path
import random
import sqlite3
from statistics import median, quantiles
from time import perf_counter

from .retrieval import PrintingIndex, Reading, _digital


def replay(database):
    """Test exact database keys. This is not an OCR or real-world accuracy test."""
    uri = Path(database).resolve().as_uri() + "?mode=ro"
    with closing(sqlite3.connect(uri, uri=True)) as db:
        db.execute("BEGIN")
        started = perf_counter()
        index = PrintingIndex(db)
        build = perf_counter() - started
        cases, identities = {}, {}
        digital = lru_cache(maxsize=64)(_digital)
        for uid, sid, name, code, number, games, front in db.execute("""
            SELECT c.card_uuid,c.scryfall_id,c.card_name,c.set_code,c.collector_number,
                   s.games,c.front_face_name
            FROM chaos_cards c LEFT JOIN scryfall_default_cards s USING (scryfall_id)
        """):
            if digital(games):
                continue
            key = identities[uid] = sid or uid
            if key not in cases or front:
                cases[key] = Reading(name, code, number)
    # Shuffle so consecutive reads do not benefit from set order.
    keys = list(cases)
    random.Random(17).shuffle(keys)
    counts = Counter()
    times = []
    wrong = []
    for key in keys:
        start = perf_counter()
        result = index.lookup(cases[key])
        times.append((perf_counter() - start) * 1000)
        counts[result["reason"]] += 1
        if result["status"] == "matched":
            candidate = result["candidates"][0]
            if identities[candidate["card_uuid"]] != key:
                wrong.append(key)
    return dict(indexed=len(index), cases=len(cases), reasons=counts,
                incorrect_automatic=len(wrong), examples=wrong[:5],
                build_seconds=round(build, 3), total_lookup_seconds=round(sum(times) / 1000, 3),
                median_ms=round(median(times), 4) if times else None,
                p95_ms=round(quantiles(times, n=100)[94], 4) if len(times) > 1 else None)


def icons(database):
    """Same-source simulated symbols. Test the matcher, not camera segmentation."""
    import paths
    from PIL import Image, ImageFilter, ImageOps
    from .symbols import SymbolIndex, _render

    index = SymbolIndex.open(database)
    counts = Counter()
    uri = Path(database).resolve().as_uri() + "?mode=ro"
    with closing(sqlite3.connect(uri, uri=True)) as db:
        locations = dict(db.execute("SELECT set_code, local_icon_svg_path FROM sets"))
    for codes in index.codes:
        files = (Path(root) / "static" / locations[code] for code in codes
                 for root in (paths.RUNTIME_BASE_DIR, paths.BUNDLE_BASE_DIR))
        source = next((p for p in files if p.is_file()), None)
        if not source:
            counts["missing"] += 1
            continue
        original = _render(source.read_bytes())
        mask = ImageOps.pad(original.getchannel("A"), (44, 44), method=Image.Resampling.LANCZOS)
        crop = Image.new("RGB", mask.size, "#e8dcc1")
        crop.paste((30, 23, 45), mask=mask)
        guess = index.suggest(crop.filter(ImageFilter.GaussianBlur(.45)))
        if not guess:
            counts["abstained"] += 1
        elif guess == codes:
            counts["correct_group"] += 1
        else:
            counts["wrong_group"] += 1
    return dict(groups=len(index), set_codes=sum(map(len, index.codes)), results=counts)


def main():
    import paths
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", default=paths.DATABASE_PATH)
    parser.add_argument("--symbols", action="store_true", help="Include rendered icon comparisons")
    args = parser.parse_args()
    report = {"metadata_replay": replay(args.database)}
    if args.symbols:
        report["synthetic_symbols"] = icons(args.database)
    print(json.dumps(report, indent=2))
    if report["metadata_replay"]["incorrect_automatic"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
