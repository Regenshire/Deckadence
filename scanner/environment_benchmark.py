"""Synthetic environment changes and repeated identical copies. No camera or library."""
import argparse
from collections import Counter
import json
from time import perf_counter

import cv2 as cv
import numpy as np

from .tracking import CaptureTracker
from .tracking_benchmark import place, target


CASES = ("edge_motion", "mat_shift", "dark_drift", "sleeve_glare", "hand", "clipped")


def _background(rng, case):
    if case == "mat_shift":
        texture = rng.integers(35, 220, (24, 31, 3), dtype=np.uint8)
        return cv.resize(texture, (680, 560), interpolation=cv.INTER_CUBIC)
    shade = rng.integers(16, 31) if case == "dark_drift" else rng.integers(64, 216)
    return np.full((560, 680, 3), shade, np.uint8)


def _move(mat, case, tick, dx, dy):
    if case == "mat_shift":
        xy = np.float32([[1, 0, dx + tick % 2], [0, 1, dy]])
        return cv.warpAffine(mat, xy, (680, 560), borderMode=cv.BORDER_REFLECT)
    frame = mat.copy()
    if case == "edge_motion":
        y = 20 + tick * 23
        cv.rectangle(frame, (0, y), (49, y + 197), (31, 48, 242), -1)
    if case == "dark_drift":
        frame += 9
    return frame


def _trial(rng, case):
    mat = _background(rng, case)
    card = target(rng)
    cv.putText(card, "U 0024", (23, 444), cv.FONT_HERSHEY_SIMPLEX, .31, (245, 245, 245))
    cv.putText(card, "ABC EN", (23, 454), cv.FONT_HERSHEY_SIMPLEX, .31, (245, 245, 245))
    angle = rng.uniform(-4., 4.)
    dx, dy = rng.integers(4, 13, size=2) * rng.choice([-1, 1], size=2)
    surfaces = [_move(mat, case, i, dx, dy) for i in range(5)]
    originals = [place(background, card, angle=angle) for background in surfaces]
    tracker = CaptureTracker()
    tracker.detector.calibrate(mat)
    elapsed = []
    counts = Counter()
    time_ms = 0

    def feed(frames):
        nonlocal time_ms
        captures = []
        for frame in frames:
            time_ms += 50
            start = perf_counter()
            event = tracker.feed(frame, time_ms)
            elapsed.append((perf_counter() - start) * 1000)
            if event.state == "captured":
                captures.append(event.crop)
        return captures

    # A partial presentation must not be counted before the full card is visible.
    if case == "clipped":
        partial = place(mat, card, x=170, y=-10)
        counts["premature"] += len(feed([partial] * 4))
    attempts = originals.copy()
    if case == "sleeve_glare":
        attempts[0] = originals[0].copy()
        cv.line(attempts[0], (191, 79), (471, 79), (255, 255, 255), 26)
    captures = feed(attempts)
    counts["missed_first"] += int(not captures)
    counts["extra_first"] += max(0, len(captures) - 1)
    if not captures:
        return counts, elapsed
    # The synthetic footer includes a white collector line and language line on black.
    bottom = cv.cvtColor(captures[0][872:912, 40:126], cv.COLOR_BGR2GRAY)
    counts["footer_lost"] += int(np.count_nonzero(bottom > 80) < 60 or np.median(bottom) > 50)
    counts["title_glare"] += int((captures[0][64:92, 65:498] > 247).mean() > .6)
    lock = tracker.locked_id
    held = []
    for i, frame in enumerate(originals):
        disturbed = frame.copy()
        if case in ("hand", "dark_drift", "edge_motion"):
            cv.ellipse(disturbed, (320, 97 + 22*i), (163, 157), 15, 0, 360, (71, 110, 149), -1)
        elif case == "sleeve_glare":
            cv.line(disturbed, (212 + 16*i, 500), (410 + 13*i, 30), (255, 255, 255), 100)
        elif case == "clipped":
            disturbed = place(mat, card, x=-int(rng.integers(306, 330)))
        held.append(disturbed)
    counts["extra_held"] += len(feed(held + originals[:4]))
    counts["spurious_release"] += int(tracker.locked_id != lock)
    # No unambiguous gap while an object still blocks the center of the mat.
    occlusion = surfaces[-1].copy()
    cv.ellipse(occlusion, (322, 280), (93, 149), 12, 0, 360, (64, 116, 205), -1)
    counts["extra_held"] += len(feed([occlusion] * 4))
    counts["obstructed_release"] += int(tracker.locked_id != lock)
    counts["extra_empty"] += len(feed(surfaces))
    counts["missed_gap"] += int(tracker.locked_id is not None)
    again = feed(originals)
    counts["missed_copy"] += int(not again)
    counts["extra_copy"] += max(0, len(again) - 1)
    return counts, elapsed


def run(count=60, seed=4242):
    rng = np.random.default_rng(seed)
    times, results = [], {}
    for i in range(count):
        case = CASES[i % len(CASES)]
        failures, elapsed = _trial(rng, case)
        stats = results.setdefault(case, Counter())
        stats["trials"] += 1
        stats.update(+failures)
        times.extend(elapsed)
    return dict(seed=seed, trials=count, frames=len(times), cases=results,
                ms_p50_p95=[round(float(t), 2) for t in np.percentile(times, [50, 95])])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--count", type=int, default=60)
    parser.add_argument("--seed", type=int, default=4242)
    args = parser.parse_args()
    if args.count < 1:
        parser.error("Expected at least one trial")
    result = run(args.count, args.seed)
    print(json.dumps(result, indent=2))
    if any(len(stats) > 1 for stats in result["cases"].values()):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
