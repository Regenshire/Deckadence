"""Compare paired synthetic scans of older originals and reprints with optional art.

Only the test harness knows the target UUID. Candidate references are restricted to
existing local cache files. No camera access, downloads, catalogue or queue writes.
"""
import argparse
from collections import Counter
from copy import deepcopy
import json
import random
from time import perf_counter

import cv2 as cv
import numpy as np

from .camera import CardDetector
from .camera_benchmark import _stored, camera_frame, outcome, subjects
from .confirmation import ArtConfirmation
from .ocr import CameraReader, warm_reader
from .retrieval import PrintingIndex
from .symbols import SymbolIndex


def _pairs(database, folder, index, seed):
    found = {}
    for frame in ("1997", "2003"):
        for row in subjects(database, folder, (), seed, known_paper=True, frame_version=frame):
            found[row[0]] = row[3]
    originals = {(card.code, card.number, card.name): card.uuid for card in index._cards
                 if card.uuid in found and card.code != "PLST"}
    pairs = []
    for card in index._cards:
        if card.code != "PLST" or card.uuid not in found:
            continue
        uid = originals.get((card.original_code, card.original_number, card.name))
        first, second = index.quotes.get(uid), index.quotes.get(card.uuid)
        if (first and second and first.appearance == second.appearance and
                first.date == second.date and first.currency == second.currency and
                first.amount != second.amount):
            pairs.append(((uid, found[uid]), (card.uuid, found[card.uuid])))
    random.Random(seed).shuffle(pairs)
    return pairs


def _references(folder, pair, count):
    art = ArtConfirmation(folder, capacity=2)
    rows = []
    for uid, path in pair[:count]:
        art.register(path.name)
        rows.append(dict(card_uuid=uid))
    art.prepare(dict(candidates=rows))
    return art


def run(database, folder, *, count=32, seed=1775, cpu=False, obscure=False):
    index = PrintingIndex.open(database)
    pairs = _pairs(database, folder, index, seed)[:count]
    if not pairs:
        raise ValueError("No comparable locally cached original/reprint pairs")
    lines = warm_reader(acceleration=not cpu)
    reader = CameraReader(index, SymbolIndex.open(database), lines)
    detector = CardDetector()
    rng = np.random.default_rng(seed)
    modes = ("empty", "original_only", "both")
    results = {mode: Counter() for mode in modes}
    art_counts = {mode: Counter() for mode in modes}
    timings = {mode: [] for mode in modes}
    changed = misses = 0
    for number, pair in enumerate(pairs):
        references = [_references(folder, pair, size) for size in range(3)]
        for offset, (uid, path) in enumerate(pair):
            source = cv.imdecode(np.fromfile(str(path), np.uint8), cv.IMREAD_COLOR)
            if source is None:
                misses += 1
                continue
            if obscure:
                # Mask only the bottom-left stamp, preserving the copyright fraction.
                source = cv.resize(source, (672, 936))
                source[862:918, 8:53] = 126
            i = 2 * number + offset
            jitter = np.random.default_rng([seed, i, 2])
            mat, second = camera_frame(source, i, deepcopy(rng), jitter=jitter)
            _, first = camera_frame(source, i, rng)
            detector.calibrate(mat)
            views = [detector.detect(scene).crop for scene in (first, second)]
            if any(view is None for view in views):
                misses += 1
                continue
            crops = [_stored(view) for view in views]
            decisions = set()
            for mode, cache in zip(modes, references):
                reader.art = cache
                start = perf_counter()
                result = reader.identify_pair(*crops)
                timings[mode].append(1000 * (perf_counter() - start))
                key = outcome(result, uid)
                results[mode][key] += 1
                art_counts[mode][len(result.get("art_support", {}))] += 1
                decisions.add((result["status"], key, tuple(c["card_uuid"] for c in result["candidates"])))
            changed += len(decisions) > 1
    return dict(seed=seed, pairs=len(pairs), missed=misses, obscured=obscure, differences=changed,
                outcomes=results, supporting_references=art_counts,
                recognition_ms_p50_p95={k: [round(float(x), 2) for x in np.percentile(v, [50, 95])]
                                       for k, v in timings.items() if v})


def main():
    import paths
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pairs", type=int, default=32)
    parser.add_argument("--seed", type=int, default=1775)
    parser.add_argument("--obscure-mark", action="store_true")
    parser.add_argument("--cpu", action="store_true")
    args = parser.parse_args()
    if args.pairs < 1:
        parser.error("--pairs must be positive")
    data = run(paths.DATABASE_PATH, paths.CHAOS_IMAGE_CACHE_DIR, seed=args.seed,
               count=args.pairs, cpu=args.cpu, obscure=args.obscure_mark)
    print(json.dumps(data, indent=2))
    if data["differences"] or any(result.get("wrong") for result in data["outcomes"].values()):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
