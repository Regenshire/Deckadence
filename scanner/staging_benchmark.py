"""Stress a disposable two-view queue with locally rendered camera inputs.

The source library is read-only. This benchmark intentionally cycles a small
pool of views so capture count can increase independently of input memory.
"""
import argparse
from collections import Counter
from copy import deepcopy
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter

import cv2 as cv
import numpy as np

from .camera import CardDetector
from .camera_benchmark import camera_frame, outcome, subjects
from .ocr import CameraReader, warm_reader
from .replay import recognition_worker
from .retrieval import PrintingIndex
from .staging import Batch
from .symbols import SymbolIndex
from .tracking import Event


def _views(rows, seed):
    rng = np.random.default_rng(seed)
    detector = CardDetector()
    inputs = []
    for i, (uid, _, _, path) in enumerate(rows[:100]):
        source = cv.imdecode(np.fromfile(str(path), np.uint8), cv.IMREAD_COLOR)
        if source is None:
            continue
        jitter = np.random.default_rng([seed, i, 2])
        mat, second = camera_frame(source, i, deepcopy(rng), jitter=jitter)
        _, first = camera_frame(source, i, rng)
        detector.calibrate(mat)
        a, b = detector.detect(first).crop, detector.detect(second).crop
        if a is not None and b is not None:
            inputs.append((uid, a, b))
        if len(inputs) == 32:
            break
    if not inputs:
        raise ValueError("No suitable two-view local test inputs")
    return inputs


def run_queue(path, reader, inputs, count):
    if count < 4 or not inputs or path.exists():
        raise ValueError("Expected a new queue, test inputs and at least four presentations")
    batch = Batch(path)
    timings = []

    def stage(writer, i):
        _, primary, alternate = inputs[i % len(inputs)]
        event = Event("captured", str(i), primary, alternate)
        start = perf_counter()
        if not writer.stage(event):
            raise RuntimeError("A new capture was rejected")
        timings.append(1000 * (perf_counter() - start))
        if i % 23 == 0 and writer.stage(event):
            raise RuntimeError("A repeated capture was duplicated")

    start = perf_counter()
    reopen = max(1, count * 3 // 10)
    with batch.writer() as writer:
        for i in range(reopen):
            stage(writer, i)
    batch = Batch(path)
    if batch.locked_id != str(reopen - 1):
        raise RuntimeError("Lost the physical lock on reopen")
    with batch.writer() as writer, recognition_worker(batch, reader) as wake:
        for i in range(reopen, count):
            stage(writer, i)
            wake()
    elapsed = perf_counter() - start
    outcomes = Counter()
    after = 0
    while rows := batch.results(after=after):
        for row in rows:
            if row["sequence"] != after + 1 or row["capture_id"] != str(after):
                raise RuntimeError("Missing or out-of-order capture")
            key = row["status"]
            if key in ("identified", "provisional"):
                uid = inputs[after % len(inputs)][0]
                key = outcome(row["result"], uid)
            outcomes[key] += 1
            after += 1
    if after != count or batch.locked_id != str(count - 1):
        raise RuntimeError("Final batch or physical lock did not match the input")
    return dict(tested=count, inputs=len(inputs), reopened_after=reopen,
                duplicate_submissions=len(range(0, count, 23)), outcomes=outcomes,
                elapsed_seconds=round(elapsed, 2), database_mib=round(path.stat().st_size / 2**20, 1),
                stage_ms_p50_p95=[round(float(t), 2) for t in np.percentile(timings, [50, 95])],
                stage_ms_p99=round(float(np.percentile(timings, 99)), 2))


def main():
    import paths
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--count", type=int, default=100)
    parser.add_argument("--seed", type=int, default=61)
    parser.add_argument("--cpu", action="store_true")
    args = parser.parse_args()
    if args.count < 4:
        parser.error("At least four presentations required")
    reader = CameraReader(PrintingIndex.open(), SymbolIndex.open(), warm_reader(acceleration=not args.cpu))
    rows = subjects(paths.DATABASE_PATH, paths.CHAOS_IMAGE_CACHE_DIR, [], args.seed, known_paper=True)
    inputs = _views(rows, args.seed)
    with TemporaryDirectory() as folder:
        report = run_queue(Path(folder) / "queue.scan.sqlite3", reader, inputs, args.count)
    print(json.dumps(dict(report, provider=reader.lines.provider, seed=args.seed), indent=2))
    if set(report["outcomes"]) - {"correct", "review", "provisional_correct", "provisional_wrong"}:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
