"""Reproducible loose-guide simulation on cached references. No live camera required."""
from argparse import ArgumentParser
from collections import Counter
from contextlib import closing
import sqlite3
from pathlib import Path
from time import perf_counter

import cv2 as cv
import numpy as np

from .camera_benchmark import subjects
from .live import _card_in_guide, identify, prepare
from .models import ARTWORK, model_path


def loose_guide(image, rng, index):
    height = int(rng.uniform(490,865))
    width = int(height*672/936)
    frame = np.full((1024,736,3), [20,17,11], np.uint8)
    img = cv.resize(image, (width,height), interpolation=cv.INTER_AREA)
    x,y = round((736-width)*rng.uniform(.2,.8)), round((1024-height)*rng.uniform(.2,.8))
    frame[y:y+height, x:x+width] = img
    angle = rng.uniform(-6,6) + (180 if index%5==4 else 0)
    photo = cv.warpAffine(frame, cv.getRotationMatrix2D((368,512),float(angle),1.), (736,1024))
    photo = cv.GaussianBlur(photo, (7,7), rng.uniform(.9,1.9))
    return cv.imdecode(cv.imencode(".jpg", photo, [cv.IMWRITE_JPEG_QUALITY,81])[1], cv.IMREAD_COLOR)


def recognizer(database, visual_only=False, no_art=False):
    """Build a separate reader for ablations without changing the application's cache."""
    if not visual_only and not no_art:
        prepare(database)
        return lambda image: identify(database, image, include_appearance=True)

    from types import SimpleNamespace
    from .retrieval import PrintingIndex
    from .vision import VisionReader
    if visual_only:
        # DBNet may locate the title. Neither the strict reader nor the line
        # transcriber supplies words, digits or a shortlist of candidates.
        engine = SimpleNamespace(index=PrintingIndex.open(database), lines=lambda views: [])
    else:
        from .live import reader
        engine = reader(database)
    visual = VisionReader(engine, model_path(ARTWORK, database.parent / "data/cache"), database)
    if no_art:
        visual.model = None
    if visual_only and not visual.title_model:
        raise ValueError("The title model is missing.")
    if not no_art and not visual.model:
        raise ValueError("The illustration model is missing.")

    def recognize(image):
        from .fast import recognize as fast_read
        outline = np.float32([[0,0],[1,0],[1,1],[0,1]])
        framed = _card_in_guide(image, outline)
        quick = fast_read(visual, image, outline, framed is not None)
        if quick:
            return quick[0]
        if framed is not None:
            image = framed
        if visual_only:
            result = dict(status="unresolved",candidates=[])
        else:
            result = engine.identify(cv.resize(image,(672,936),interpolation=(
                cv.INTER_AREA if image.shape[0] >= 936 else cv.INTER_CUBIC)))
        return visual.review(image,result)
    return recognize


def run(database, originals, count, seed, frame_version, visual_only=False, no_art=False):
    rng = np.random.default_rng(seed)
    samples = subjects(database, originals, [], seed, known_paper=True, frame_version=frame_version)
    with closing(sqlite3.connect(Path(database).resolve().as_uri()+"?mode=ro", uri=True)) as db:
        numbers = dict(db.execute("SELECT card_uuid,collector_number FROM chaos_cards"))
    startup = perf_counter()
    recognize = recognizer(database,visual_only,no_art)
    summary = Counter(startup_ms=round((perf_counter()-startup)*1000))
    timings = []
    for i, (uid,name,code,path) in enumerate(samples[:count]):
        original = cv.imdecode(np.frombuffer(path.read_bytes(),np.uint8),cv.IMREAD_COLOR)
        if original is None:
            continue
        photo = loose_guide(original,rng,i)
        start = perf_counter()
        result = recognize(photo)
        timings.append(perf_counter()-start)
        first = (result["candidates"] or [{}])[0]
        summary["trials"] += 1
        summary["right_name"] += int(first.get("name")==name)
        summary["right_printing"] += int(first.get("card_uuid")==uid)
        summary["right_set"] += int(first.get("set_code")==code)
        summary["right_number"] += int(bool(first) and numbers.get(first["card_uuid"])==numbers[uid])
        summary["fast_path"] += int(result.get("evidence")=="printing")
        automatic = bool(first) and result["status"] not in ("unknown","unresolved","unavailable")
        summary["automatic"] += int(automatic)
        summary["wrong_automatic"] += int(automatic and first["card_uuid"]!=uid)
        summary["wrong_name"] += int(bool(first) and first.get("name")!=name)
        summary["in_top_five"] += int(any(c["card_uuid"]==uid for c in result["candidates"][:5]))
    if not timings:
        raise ValueError("No cached paper printings for this frame.")
    summary["median_ms"], summary["p95_ms"] = map(int,np.round(np.percentile(timings,[50,95])*1000))
    return dict(summary)


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--count",type=int,default=48)
    parser.add_argument("--seed",type=int,default=9382)
    parser.add_argument("--frame",default="2015")
    parser.add_argument("--visual-only",action="store_true",help="Disable title and number transcription")
    parser.add_argument("--no-art",action="store_true",help="Withhold all reference illustrations")
    args = parser.parse_args()
    print(run(Path("cards.db").resolve(), Path("data/chaos_image_cache"),
              args.count,args.seed,args.frame,args.visual_only,args.no_art))

