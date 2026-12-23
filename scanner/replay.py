"""Headless scanner runner. Accept a local recording or drain a saved scanner batch."""
import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
import json
import math
from pathlib import Path
from threading import Event

import cv2 as cv

from .camera import CardDetector
from .ocr import CameraReader, warm_reader
from .retrieval import PrintingIndex
from .staging import Batch
from .intake import BufferedIntake
from .symbols import SymbolIndex
from .tracking import TrackingPolicy


@contextmanager
def recognition_worker(batch, reader):
    """Drain pending work on one consumer without queuing full preview frames in RAM."""
    wake, stop = Event(), Event()

    def run():
        with batch.worker(reader) as step:
            while True:
                if step():
                    continue
                if stop.is_set() and not wake.is_set():
                    return
                wake.wait()
                wake.clear()

    with ThreadPoolExecutor(max_workers=1, thread_name_prefix="scan-reader") as pool:
        consumer = pool.submit(run)
        try:
            yield wake.set
        finally:
            stop.set()
            wake.set()
            consumer.result()


def replay(frames, batch, reader, *, mat, allow_slides=True, capacity=8):
    """frames yields (source timestamp in milliseconds, BGR image) in presentation order."""
    detector = CardDetector()
    detector.calibrate(mat)
    states = Counter()
    policy = TrackingPolicy(allow_slides=allow_slides)
    # Refuse an overlapping source before starting a second recognition worker.
    with BufferedIntake(batch, detector, policy, capacity=capacity) as intake:
        with recognition_worker(batch, reader) as wake:
            def receive(wait=False):
                receipt = intake.poll(wait=wait)
                if receipt is None:
                    return False
                if receipt.state == "save_failed":
                    raise OSError("Could not save a scan during playback")
                if receipt.state == "queued":
                    wake()
                    states["queued"] += 1
                elif receipt.state == "undone":
                    states["undone"] += 1
                else:
                    states["ready"] += 1
                return True

            for timestamp, frame in frames:
                while receive():
                    pass
                event = intake.feed(frame, timestamp)
                while event.state == "backpressure":
                    # A recorded frame can wait for capacity without losing
                    # its original timestamp or advancing the tracker twice.
                    receive(wait=True)
                    event = intake.feed(frame, timestamp)
                if event.state == "save_failed":
                    raise OSError("Could not save a scan during playback")
                if event.state not in ("saving", "releasing"):
                    states[event.state] += 1
            while receive(wait=True):
                pass
    return dict(states)


def video_frames(video, rate, sample_rate):
    if not all(math.isfinite(x) and x > 0 for x in (rate, sample_rate)):
        raise ValueError("Video and sample rates must be positive")
    origin = None
    next_tick = 0
    n = 0
    while True:
        ok, frame = video.read()
        if not ok:
            return
        timestamp = video.get(cv.CAP_PROP_POS_MSEC)
        if not math.isfinite(timestamp) or timestamp < 0 or (timestamp == 0 and n):
            timestamp = (origin or 0.) + n * 1000 / rate
        if origin is None:
            origin = timestamp
        n += 1
        # Index the original grid rather than accumulating a fractional period.
        # A sub-microsecond tolerance keeps exact 24/30/60 Hz frames on their
        # intended tick. Repeated positive timestamps cannot create new frames.
        tick = math.floor(((timestamp - origin) + 1e-6) * sample_rate / 1000)
        if tick >= next_tick:
            yield timestamp, frame
            next_tick = tick + 1


def run_file(source, batch, reader, *, sample_rate=30, allow_slides=True):
    """The first frame must be an unobstructed view of the scanning surface."""
    path = Path(source).resolve(strict=True)
    if not path.is_file() or path.suffix.lower() not in (".mp4", ".mkv", ".mov", ".webm", ".avi"):
        raise ValueError("Expected a local camera recording")
    if not 10 <= sample_rate <= 60:
        raise ValueError("Use a sample rate between 10 and 60")
    video = cv.VideoCapture(str(path), cv.CAP_FFMPEG)
    try:
        ok, empty = video.read()
        if not ok or CardDetector().detect(empty).state == "card":
            raise ValueError("A readable, empty first frame is required for calibration")
        rate = video.get(cv.CAP_PROP_FPS)
        if not math.isfinite(rate) or rate <= 0:
            raise ValueError("Cannot establish video frame rate")
        return replay(video_frames(video, rate, sample_rate), batch, reader, mat=empty,
                      allow_slides=allow_slides)
    finally:
        video.release()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--batch", type=Path, required=True, help="Dedicated .scan.sqlite3 file")
    parser.add_argument("--video", type=Path, help="New recording starting with an empty mat")
    parser.add_argument("--cpu", action="store_true")
    parser.add_argument("--skip-credits", action="store_true", help="Skip optional early artist and date review OCR")
    parser.add_argument("--retry-failed", action="store_true", help="Retry each failed capture in this batch once")
    parser.add_argument("--require-gap", action="store_true")
    parser.add_argument("--sample-rate", type=int, default=30)
    parser.add_argument("--database", type=Path, help="Read-only Deckadence printing library")
    args = parser.parse_args()
    if args.video and args.batch.exists():
        parser.error("Use a new batch for each video to avoid double imports")
    if not args.video and not args.batch.is_file():
        parser.error("Provide a recording or an existing pending batch")
    if args.video and args.retry_failed:
        parser.error("Use --retry-failed only when reopening an existing batch")
    reader = None
    states = {}
    batch = Batch(args.batch) if not args.video else None
    counts = batch.counts() if batch else {}
    retry = args.retry_failed and counts.get("failed")
    if args.video or counts.get("pending") or retry:
        reader = CameraReader(PrintingIndex.open(args.database), SymbolIndex.open(args.database),
                              warm_reader(acceleration=not args.cpu), review_credits=not args.skip_credits)
        if args.video:
            batch = Batch(args.batch)
            states = run_file(args.video, batch, reader, sample_rate=args.sample_rate,
                              allow_slides=not args.require_gap)
        else:
            if retry:
                batch.retry_failed()
            with batch.worker(reader) as step:
                while step():
                    pass
        counts = batch.counts()
    print(json.dumps(dict(provider=reader.lines.provider if reader else None,
                          frames=states, captures=counts), indent=2))


if __name__ == "__main__":
    main()
