"""Deterministic movement replay, separate from printing recognition. No camera needed."""
import argparse
from collections import Counter
from contextlib import nullcontext
from threading import Event as Signal
import json
import random
from time import perf_counter

import cv2 as cv
import numpy as np

from .camera import CardDetector
from .intake import BufferedIntake
from .tracking import CaptureTracker, TrackingPolicy


def target(rng):
    """Synthetic printed target with reproducible high-detail regions."""
    image = np.full((468, 336, 3), 7, np.uint8)
    image[14:432, 14:322] = [211, 217, 198]
    pattern = rng.integers(0, 255, (38, 44, 3), dtype=np.uint8)
    image[50:260, 25:311] = cv.resize(pattern, (286, 210), interpolation=cv.INTER_CUBIC)
    for y in (40, 285, 315, 340, 370, 400):
        cv.putText(image, str(rng.integers(100000000, 999999999)), (30, y),
                   cv.FONT_HERSHEY_SIMPLEX, .62, (13, 17, 19), 2)
    return image


def place(mat, card, x=170, y=46, angle=0):
    h, w = card.shape[:2]
    affine = cv.getRotationMatrix2D((w / 2, h / 2), angle, 1)
    affine[:, 2] += (x, y)
    dst = mat.copy()
    return cv.warpAffine(card, affine, (dst.shape[1], dst.shape[0]), dst=dst,
                         borderMode=cv.BORDER_TRANSPARENT)


def run(count, seed=1337):
    rng = np.random.default_rng(seed)
    order = random.Random(seed)
    stats, elapsed = Counter(), []
    cases = ("glare", "blur", "hand", "rotate", "gap", "lost", "pause", "jitter")
    for i in range(count):
        case = cases[i % len(cases)]
        mat = np.full((560, 680, 3), order.randint(52, 229), np.uint8)
        first = target(rng)
        frame = place(mat, first, angle=order.uniform(-4, 4))
        detector = CardDetector()
        detector.calibrate(mat)
        tracker = CaptureTracker(detector)
        timestamp = 0
        rate = order.choice((24, 30, 15, 20))
        step = 1000 / rate

        def count_events(images):
            nonlocal timestamp
            captured = 0
            for sample in images:
                timestamp += step
                t = perf_counter()
                event = tracker.feed(sample, timestamp)
                elapsed.append((perf_counter() - t) * 1000)
                captured += event.state == "captured"
            return captured

        if count_events([frame] * 5) != 1:
            stats["initial_failures"] += 1
            continue
        stats["initial_captures"] += 1
        disturbed = frame.copy()
        frames = [disturbed] * 4
        if case == "glare":
            cv.line(disturbed, (196, 483), (478, 44), (255, 255, 255), 90)
        elif case == "blur":
            frames = [cv.GaussianBlur(frame, (0, 0), 5)] * 4
        elif case == "hand":
            cv.ellipse(disturbed, (319, 140), (202, 171), 0, 0, 360, (71, 110, 149), -1)
        elif case == "rotate":
            frames = [place(mat, first[::-1, ::-1])] * 4
        elif case == "gap":
            frames = [mat, mat]
        elif case == "lost":
            timestamp += 30000
            frames = [None, mat, None, frame]
        elif case == "pause":
            tracker.resume()
            timestamp = 0
        elif case == "jitter":
            frames = [place(mat, first, order.randint(150, 190), 42, order.uniform(-7, 7))
                      for _ in range(4)]
        extra = count_events(frames + [frame] * 4)
        stats["extra_while_held"] += extra
        if extra:
            stats[case + "_duplicates"] += extra

        if i % 3 == 0:
            observed = count_events([mat] * 5 + [frame] * 5)
            mode = "same_after_gap"
        else:
            identical = i % 3 == 1
            second = first if identical else target(rng)
            motion = [place(frame, second, x=170+shift) for shift in (280, 220, 165, 104, 55)]
            observed = count_events(motion + [place(mat, second)] * 5)
            mode = "identical_slide" if identical else "different_slide"
        expected = int(mode != "identical_slide")
        stats[mode + "_trials"] += 1
        stats[mode + "_misses"] += max(0, expected - observed)
        stats[mode + "_extras"] += max(0, observed - expected)
    return dict(trials=count, frames=len(elapsed), counts=stats,
                ms_p50_p95=[round(float(x), 2) for x in np.percentile(elapsed, [50, 95])])


class _DelayedBatch:
    """Gated in-memory writer for a deterministic media-time delay."""
    locked_id = None

    def __init__(self):
        self.gate = Signal()
        self.ids = []

    def capture_owner(self):
        return nullcontext(self.locked_id)

    def writer(self, *, timeout=.25):
        return nullcontext(self)

    def stage(self, event):
        if not self.gate.wait(5):
            raise TimeoutError("Timing probe did not release the writer")
        self.ids.append(event.capture_id)
        self.locked_id = event.capture_id

    def release(self, capture_id):
        if self.locked_id != capture_id:
            raise RuntimeError("Out-of-order release")
        self.locked_id = None


def _gap_trial(face, empty, fps, hold, gap, delay, buffered):
    class Replay:
        @staticmethod
        def detect(view):
            return view

    policy = TrackingPolicy(allow_slides=False)
    batch = _DelayedBatch()
    session = (BufferedIntake(batch, Replay(), policy) if buffered
               else nullcontext(CaptureTracker(Replay(), policy)))
    with session as intake:
        first = None
        captures = 0
        try:
            for i in range(50):
                # Integer input boundaries isolate media timestamp rounding.
                age = 0 if first is None else (i - first) * 1000
                if first is not None and age < delay * fps:
                    if not buffered:
                        continue
                elif first is not None:
                    batch.gate.set()
                clear = first is not None and hold * fps <= age < (hold + gap) * fps
                event = intake.feed(empty if clear else face, i * 1000 / fps)
                if event.state in ("backpressure", "save_failed"):
                    raise RuntimeError(event.state)
                if event.state in ("captured", "saving"):
                    captures += 1
                    if first is None:
                        first = i
        finally:
            batch.gate.set()
    if buffered:
        saved = []
        while receipt := intake.poll():
            if receipt.state == "queued":
                saved.append(receipt.capture_id)
        if saved != batch.ids or captures != len(set(saved)):
            raise RuntimeError("Capture and commit sequences disagree")
    return captures


def _gap_views():
    mat = np.full((560, 680, 3), 149, np.uint8)
    detector = CardDetector()
    detector.calibrate(mat)
    face = detector.detect(place(mat, target(np.random.default_rng(100))))
    empty = detector.detect(mat)
    if face.state != "card" or empty.state != "clear":
        raise RuntimeError("Could not initialize gap probe")
    return face, empty


def write_gap_probe(*, buffered=False):
    """Compare skipped preview frames with tracking during a simulated write stall."""
    face, empty = _gap_views()
    stats = {}
    for delay in (0, 9, 46, 162):
        counts = Counter()
        for fps in (15, 20, 24, 30):
            for hold in (0, 50, 100, 150, 250):
                for gap in (150, 200, 250, 300):
                    captures = _gap_trial(face, empty, fps, hold, gap, delay, buffered)
                    counts["trials"] += 1
                    counts["both_counted"] += int(captures == 2)
                    counts["misses"] += int(captures < 2)
                    counts["extras"] += max(0, captures - 2)
        stats[delay] = counts
    return stats


def reconnect_probe():
    """Reset media time at every point in a gap while the first save is blocked."""
    face, empty = _gap_views()
    policy = TrackingPolicy(allow_slides=False)

    class Replay:
        @staticmethod
        def detect(view):
            return view

    stats = Counter()
    for fps in (15, 20, 24, 30):
        for gap in (0, 100, 150, 200, 250, 300, 400):
            # The first clear frame arrives exactly at the start of the gap.
            frames = (gap * fps + 999) // 1000
            for split in range(frames + 1):
                batch = _DelayedBatch()
                # The capture, release and second capture can all remain in
                # flight. Keep one free slot to observe subsequent held frames.
                with BufferedIntake(batch, Replay(), policy, capacity=4) as intake:
                    try:
                        old = intake.generation
                        for i, view in enumerate([face]*8 + [empty]*split):
                            intake.feed(view, 5000 + i * 1000 / fps, generation=old)
                        token = intake.resume()
                        # These callbacks would falsely unlock a held card and
                        # advance the clock far beyond the new stream.
                        for i in range(5):
                            stale = intake.feed(empty, 8000 + i * 1000 / fps, generation=old)
                            if stale.state != "stale":
                                raise RuntimeError("An old source was processed")
                            stats["stale_discarded"] += 1
                        for i, view in enumerate([empty]*(frames - split) + [face]*8):
                            event = intake.feed(view, i * 1000 / fps, generation=token)
                            if event.state in ("save_failed", "backpressure", "stale"):
                                raise RuntimeError(event.state)
                    finally:
                        batch.gate.set()
                saved = []
                while receipt := intake.poll():
                    if receipt.state == "queued":
                        saved.append(receipt.capture_id)
                if not saved or saved != batch.ids or len(saved) != len(set(saved)) or batch.locked_id != saved[-1]:
                    raise RuntimeError("Missing, duplicated or reordered save after reconnect")
                # One uninterrupted run on either side must prove a release.
                longest = max(split, frames - split)
                clear = longest >= policy.clear_frames and (longest - 1) * 1000 >= policy.clear_ms * fps
                stats["trials"] += 1
                stats["held"] += gap == 0
                stats["verified_gaps"] += clear
                stats["short_or_split_gaps"] += gap != 0 and not clear
                stats["both_counted"] += len(saved) == 2
                stats["missed_verified"] += clear and len(saved) == 1
                stats["extras"] += max(0, len(saved) - 1 - int(clear))
    return stats


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--count", type=int, default=100)
    parser.add_argument("--seed", type=int, default=1337)
    parser.add_argument("--write-gaps", action="store_true", help="Simulate preview frames lost to capture writes")
    parser.add_argument("--reconnects", action="store_true", help="Restart during a delayed capture")
    args = parser.parse_args()
    if args.reconnects:
        counts = reconnect_probe()
        print(json.dumps(counts, indent=2))
        if counts["extras"] or counts["missed_verified"]:
            raise SystemExit(1)
        return
    if args.write_gaps:
        sync = write_gap_probe()
        buffered = write_gap_probe(buffered=True)
        print(json.dumps(dict(synchronous=sync, buffered=buffered), indent=2))
        if any(row["extras"] or row["misses"] > sync[0]["misses"] for row in buffered.values()):
            raise SystemExit(1)
        return
    if args.count <= 0:
        parser.error("--count must be positive")
    result = run(args.count, args.seed)
    print(json.dumps(result, indent=2))
    counts = result["counts"]
    if (counts["extra_while_held"] or counts["initial_failures"]
            or any(value for name, value in counts.items() if name.endswith(("_extras", "_misses")))):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
