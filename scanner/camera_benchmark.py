"""Reproducible synthetic camera benchmark using original local images as test subjects.

These inputs are rendered photos of the card, never a retrieval reference. The
recognizer sees only pixels. No images, inventory rows or reference downloads are
created. Treat results as controlled replays, not measurements of a physical camera.
"""
import argparse
from collections import Counter
from contextlib import closing
from copy import deepcopy
import json
from pathlib import Path
import random
import sqlite3
from time import perf_counter

import cv2 as cv
import numpy as np

from .camera import CardDetector
from .ocr import CameraReader, warm_reader
from .retrieval import PrintingIndex
from .symbols import SymbolIndex


def subjects(database, originals, sets, seed, *, known_paper=False, frame_version="2015"):
    files = {}
    for path in Path(originals).iterdir():
        if (path.name[36:44] == "_single_" and path.suffix.lower() in {".jpg", ".png"}
                and not path.is_symlink() and path.is_file()):
            uid = path.name[:36]
            if uid not in files or path.name < files[uid].name:
                files[uid] = path
    with closing(sqlite3.connect(Path(database).resolve().as_uri() + "?mode=ro", uri=True)) as db:
        rows = []
        for uid, name, code, games in db.execute("""
            SELECT c.card_uuid,c.card_name,c.set_code,s.games FROM chaos_cards c
            LEFT JOIN scryfall_default_cards s ON s.scryfall_id=c.scryfall_id
            WHERE c.layout='normal' AND c.frame_version=? ORDER BY c.card_uuid
        """, (frame_version,)):
            if uid not in files or (sets and code not in sets):
                continue
            if known_paper:
                try:
                    modes = json.loads(games or "[]")
                except (ValueError, TypeError):
                    continue
                if not isinstance(modes, list) or "paper" not in modes:
                    continue
            rows.append((uid, name, code, files[uid]))
    random.Random(seed).shuffle(rows)
    return rows


def camera_frame(image, index, rng, *, jitter=None):
    """Vary orientation, perspective, illumination, mat tone, resolution and JPEG loss."""
    shade = (152, 41, 218, 92)[index % 4]
    mat = np.full((960, 1280, 3), shade, np.uint8)
    h, w = image.shape[:2]
    source = np.float32([[0, 0], [w-1, 0], [w-1, h-1], [0, h-1]])
    scale = rng.uniform(.72, 1.15)
    roll = index % 5 == 0
    angle = rng.uniform(-9, 9) + (180 if index % 3 == 0 else 0) + (90 if roll else 0)
    card = np.float32([[-250, -348], [250, -348], [250, 348], [-250, 348]])
    matrix = cv.getRotationMatrix2D((0, 0), angle, scale)
    target = cv.transform(card[None], matrix)[0] + np.float32([640, 480])
    target += rng.uniform(-12, 12, target.shape).astype(np.float32)
    if jitter is not None:
        # Render the same presentation a second time with a small camera shift.
        target += jitter.uniform(-2, 2, target.shape).astype(np.float32)
    transform = cv.getPerspectiveTransform(source, target)
    photo = cv.convertScaleAbs(image, alpha=rng.uniform(.79, 1.04), beta=rng.uniform(0, 6))
    if jitter is not None:
        photo = cv.convertScaleAbs(photo, alpha=jitter.uniform(.91, 1.09))
    scene = cv.warpPerspective(photo, transform, (1280, 960), dst=mat.copy(), borderMode=cv.BORDER_TRANSPARENT)
    encoded = cv.imencode(".jpg", scene, [cv.IMWRITE_JPEG_QUALITY, int(rng.integers(76, 97))])[1]
    return mat, cv.imdecode(encoded, cv.IMREAD_COLOR)


def _stored(crop):
    # Reproduce the batch JPEG round trip without opening a database for writes.
    encoded = cv.imencode(".jpg", crop, [cv.IMWRITE_JPEG_QUALITY, 96])[1]
    return cv.imdecode(encoded, cv.IMREAD_COLOR)


def outcome(result, uid):
    """Measure provisional suggestions separately from exact printing assignments."""
    if result["status"] in ("matched", "provisional"):
        prefix = "provisional_" if result["status"] == "provisional" else ""
        return prefix + ("correct" if result["candidates"][0]["card_uuid"] == uid else "wrong")
    return result["reason"]


def run(database, originals, *, count=120, sets=(), seed=42, cpu=False, known_paper=False, paired=False,
        frame_version="2015"):
    rows = subjects(database, originals, sets, seed, known_paper=known_paper, frame_version=frame_version)[:count]
    if not rows:
        raise ValueError("No suitable local test subjects for these sets")
    rng = np.random.default_rng(seed)
    detector = CardDetector()
    reader = CameraReader(PrintingIndex.open(database), SymbolIndex.open(database),
                          warm_reader(acceleration=not cpu))
    reasons, timings, issues = Counter(), [], []
    finishes, retries, shortlist = Counter(), Counter(), Counter()
    for index, (uid, name, code, path) in enumerate(rows):
        image = cv.imdecode(np.fromfile(str(path), dtype=np.uint8), cv.IMREAD_COLOR)
        if image is None:
            reasons["unreadable_source"] += 1
            continue
        # Clone the generator to keep the primary sequence identical to single-view runs.
        second_frame = None
        if paired:
            _, second_frame = camera_frame(image, index, deepcopy(rng),
                                           jitter=np.random.default_rng([seed, index, 2]))
        mat, frame = camera_frame(image, index, rng)
        detector.calibrate(mat)
        start = perf_counter()
        view = detector.detect(frame)
        if view.crop is None:
            reasons["detection_" + view.state] += 1
            continue
        if paired:
            alternate = detector.detect(second_frame)
            primary = _stored(view.crop)
            if alternate.crop is None:
                retries["missing_alternate"] += 1
                result = reader.identify(primary)
            else:
                retries["available"] += 1
                result = reader.identify_pair(primary, _stored(alternate.crop))
                if "recovered_from" in result:
                    retries["recovered"] += 1
                elif "second_read" in result:
                    retries["still_unresolved"] += 1
        else:
            result = reader.identify(view.crop)
        timings.append((perf_counter() - start) * 1000)
        key = outcome(result, uid)
        reasons[key] += 1
        before = result.get("credit_review", {}).get("initial_candidates", result["candidates"])
        prior = any(item["card_uuid"] == uid for item in before)
        present = any(item["card_uuid"] == uid for item in result["candidates"])
        shortlist["before_credits"] += prior
        shortlist["with_credits"] += present
        shortlist["lost"] += prior and not present
        if key == "correct":
            finishes[result["finish"]["status"]] += 1
        if key == "wrong" or (key != "correct" and len(issues) < 6):
            issues.append(dict(name=name, code=code, reason=key, uuid=uid,
                               fields=[entry["text"] for entry in result["ocr"].values()]))
    return dict(provider=reader.lines.provider, population="known_paper" if known_paper else "mixed", seed=seed, tested=len(rows), outcomes=reasons, finishes=finishes,
                frame_version=frame_version, paired=paired, alternate_views=retries, top_five=shortlist,
                ms_p50_p95=[round(float(x), 2) for x in np.percentile(timings, [50, 95])] if timings else [],
                examples=issues)


def main():
    import paths
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--count", type=int, default=120)
    parser.add_argument("--sets", nargs="*", default=[])
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--cpu", action="store_true")
    parser.add_argument("--frame-version", default="2015", choices=("1993", "1997", "2003", "2015", "future"))
    parser.add_argument("--paired", action="store_true", help="Simulate a second view and staging JPEG compression")
    parser.add_argument("--known-paper", action="store_true", help="Only records explicitly designated for paper play")
    args = parser.parse_args()
    if args.count <= 0:
        parser.error("--count must be positive")
    data = run(paths.DATABASE_PATH, paths.CHAOS_IMAGE_CACHE_DIR,
               count=args.count, sets=set(args.sets), seed=args.seed, cpu=args.cpu, known_paper=args.known_paper,
               paired=args.paired, frame_version=args.frame_version)
    print(json.dumps(data, indent=2))
    if data["outcomes"].get("wrong"):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
