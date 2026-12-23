"""Offline stamp stress tests. Input photos and benchmark labels stay local."""
import argparse
from collections import Counter
from copy import deepcopy
import json
from time import perf_counter

import cv2 as cv
import numpy as np

from .camera import CardDetector
from .camera_benchmark import _stored, camera_frame
from .legacy_benchmark import _pairs
from .ocr import legacy_list_mark
from .retrieval import PrintingIndex


def _conditions(crop, seed, index, view):
    """Modify just the rectified lower corner to isolate the mark detector."""
    rng = np.random.default_rng([seed, index, view])
    yield "clear", crop
    frame = crop.copy()
    corner = frame[820:936, :88]
    yy, xx = np.indices(corner.shape[:2])
    cx, cy = rng.integers(23, 41), rng.integers(60, 80)
    glow = np.exp(-((xx - cx) ** 2 / 110 + (yy - cy) ** 2 / 420))
    corner[:] = np.minimum(255, corner + glow[:, :, None] * 235)
    yield "glare", frame

    corner[:] = crop[820:936, :88]
    corner[xx + 115 - yy < rng.integers(58, 110)] = 17
    yield "clipped", frame

    corner[:] = crop[820:936, :88]
    corner[40:101, 5:58] = rng.choice([12, 76, 145, 232])
    yield "covered", frame

    corner[:] = crop[820:936, :88]
    # A sleeve edge or occluder can look deceptively like an original frame.
    corner[44:103, :rng.integers(28, 47)] = 18
    yield "partial", frame

    corner[:] = cv.blur(crop[820:936, :88], (int(rng.integers(9, 18)), 1))
    yield "motion", frame


def _measure(crop, seed, index, view):
    readings = {}
    for condition, sample in _conditions(crop, seed, index, view):
        start = perf_counter()
        mark = legacy_list_mark(sample)
        readings[condition] = (mark, 1000 * (perf_counter() - start))
    return readings


def run(database, folder, *, count=100, seed=3601):
    pairs = _pairs(database, folder, PrintingIndex.open(database), seed)[:count]
    if not pairs:
        raise ValueError("No local original/reprint pairs")
    rng = np.random.default_rng(seed)
    detector = CardDetector()
    misses = 0
    examples = []
    outcomes = {}
    timings = []
    for number, pair in enumerate(pairs):
        for offset, (uid, path) in enumerate(pair):
            source = cv.imdecode(np.fromfile(str(path), np.uint8), cv.IMREAD_COLOR)
            if source is None:
                misses += 1
                continue
            i = 2 * number + offset
            jitter = np.random.default_rng([seed, i, 2])
            mat, second = camera_frame(source, i, deepcopy(rng), jitter=jitter)
            _, first = camera_frame(source, i, rng)
            detector.calibrate(mat)
            views = [detector.detect(scene).crop for scene in (first, second)]
            if any(view is None for view in views):
                misses += 1
                continue
            a, b = (_measure(_stored(v if i % 3 else v[::-1, ::-1]), seed, i, n)
                    for n, v in enumerate(views))
            for condition, (mark, elapsed) in a.items():
                other, duration = b[condition]
                timings.extend((elapsed, duration))
                sample = outcomes.setdefault(condition, Counter())
                values = {mark, other} - {None}
                if not values:
                    sample["unknown"] += 1
                elif len(values) > 1:
                    sample["conflict"] += 1
                elif bool(offset) in values:
                    sample["reprint" if offset else "original"] += 1
                else:
                    sample["wrong"] += 1
                if any(value != bool(offset) for value in values):
                    sample["any_wrong_view"] += 1
                    if len(examples) < 10:
                        examples.append(dict(uid=uid, i=i, condition=condition, readings=[mark, other]))
    return dict(seed=seed, pairs=len(pairs), misses=misses, outcomes=outcomes, examples=examples,
                mark_ms_p50_p95=[round(float(t), 3) for t in np.percentile(timings, [50, 95])] if timings else [])


def main():
    import paths
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pairs", type=int, default=100)
    parser.add_argument("--seed", type=int, default=3601)
    args = parser.parse_args()
    if args.pairs < 1:
        parser.error("--pairs must be positive")
    data = run(paths.DATABASE_PATH, paths.CHAOS_IMAGE_CACHE_DIR, count=args.pairs, seed=args.seed)
    print(json.dumps(data, indent=2))
    if any(c.get("any_wrong_view") for c in data["outcomes"].values()) or data["outcomes"].get("covered", {}).get("unknown", 0) != 2 * data["pairs"] - data["misses"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
