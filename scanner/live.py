"""Local browser camera processing. The catalogue owns entry creation and Undo."""
from functools import lru_cache
from io import BytesIO
from pathlib import Path
from threading import Lock
from time import monotonic

import cv2 as cv
import numpy as np
from PIL import Image

from .camera import CardDetector, HEIGHT, WIDTH, View, _order, _quality, rectify, signature
from .tracking import CaptureTracker
from .finish import camera_finish
from .models import ARTWORK, TITLES, model_path
from .references import combined

sessions = {}
camera_lock, reader_lock = Lock(), Lock()


def decode(raw):
    try:
        with Image.open(BytesIO(raw), formats=["JPEG"]) as img:
            if min(img.size) < 48 or max(img.size) > 4096 or img.width * img.height > 12_000_000:
                raise ValueError("Invalid frame size")
    except (OSError, ValueError, Image.DecompressionBombError):
        raise ValueError("Invalid camera frame") from None
    frame = cv.imdecode(np.frombuffer(raw, dtype=np.uint8), cv.IMREAD_COLOR)
    if frame is None:
        raise ValueError("Cannot read camera frame")
    return frame


def end(key):
    with camera_lock:
        sessions.pop(key, None)


class MatDetector(CardDetector):
    """Fit a card against the calibrated background. Normal detection always wins."""
    last = None

    @staticmethod
    def art_present(crop):
        # The fast visual encoder is independent of the slower text reader.
        # An uncertain border may still have a distinctive illustration.
        from paths import DATABASE_PATH
        model = combined(Path(DATABASE_PATH), ARTWORK)
        if model is None:
            return False
        views = [crop, crop[14:-14,10:-10], crop[28:-28,20:-20]]
        hits = model.suggest(views + [v[::-1,::-1] for v in views], count=1)
        return bool(hits and hits[0][1] >= .86)

    @staticmethod
    def small(frame):
        return cv.resize(frame, (360, 500), interpolation=cv.INTER_AREA)

    def calibrate(self, empty):
        super().calibrate(empty)
        self.blank = self.small(empty).astype(np.int16)

    def detect(self, frame):
        view = super().detect(frame)
        if view.state == "obstructed" and hasattr(self, "blank"):
            view = self.fit_to_mat(frame) or view
        self.last = view
        return view

    def fit_to_mat(self, frame):
        # Estimate an outline from the occupied region when rounded corners,
        # sleeves or a weak border prevent a four-point contour. Reject a hand,
        # large background change, clipped bounds and inconsistent proportions.
        delta = self.small(frame).astype(np.int16) - self.blank
        rim = np.concatenate((delta[0], delta[-1], delta[:, 0], delta[:, -1]))
        delta -= np.median(rim, axis=0).clip(-24, 24).astype(np.int16)
        mask = np.uint8(np.max(np.abs(delta), axis=2) > 29) * 255
        mask = cv.morphologyEx(mask, cv.MORPH_OPEN, np.ones((3, 3), np.uint8))
        mask = cv.morphologyEx(mask, cv.MORPH_CLOSE, np.ones((13, 13), np.uint8))
        blobs, _ = cv.findContours(mask, cv.RETR_EXTERNAL, cv.CHAIN_APPROX_SIMPLE)
        large = [b for b in blobs if cv.contourArea(b) > mask.size * .06]
        if len(large) != 1:
            return None
        rect = cv.minAreaRect(large[0])
        short, long = sorted(rect[1])
        if not (short >= 120 and .64 <= short / long <= .78
                and cv.contourArea(large[0]) > .76 * short * long):
            return None
        points = _order(cv.boxPoints(rect))
        if np.any(points < 4) or np.any(points >= (356, 496)):
            return None
        # Check sides independently, even when the corners are hidden.
        probes = cv.warpPerspective(mask, cv.getPerspectiveTransform(
            points, np.float32([[8, 8], [151, 8], [151, 207], [8, 207]])), (160, 216))
        sides = (probes[:, 24:-24], probes[::-1, 24:-24],
                 probes.T[:, 24:-24], probes.T[::-1, 24:-24])
        edges = sum((s[11:16].mean(axis=0) - s[:5].mean(axis=0) > 100).mean() > .58
                    for s in sides)
        if edges < 2:
            return None
        points *= np.float32([frame.shape[1] / 360, frame.shape[0] / 500])
        crop = rectify(frame, points)
        if (edges < 3 or cv.contourArea(large[0]) <= .89 * short * long) and not self.art_present(crop):
            return None
        quality = _quality(crop)
        return View("card", points, crop, quality, signature(crop)) if quality else View("blurred")


def _include_printed_edges(frame, corners):
    """Recover a footer if the detector locked onto the artwork's inner frame."""
    center = corners.mean(axis=0)
    # Only expand when there are actual pixels beyond the outline. Check this
    # after capture so a change of crop cannot change tracking or fire twice.
    for factor in (1.16, 1.12, 1.08):
        wider = center + (corners - center) * factor
        if np.all(wider >= 0) and np.all(wider < (frame.shape[1], frame.shape[0])):
            break
    else:
        return corners
    gray = cv.cvtColor(rectify(frame, wider), cv.COLOR_BGR2GRAY)
    boundary = round(HEIGHT * (.5 + .5 / factor))
    for view in (gray, gray[::-1, ::-1]):
        # Look for several strokes of light type on dark ink outside the edge.
        patch = view[boundary+5:boundary+38, 42:200]
        light = patch > 120
        strokes = (light[:, 1:] & ~light[:, :-1]).sum(axis=1)
        if (patch < 80).mean() > .35 and patch.std() > 28 and (strokes >= 5).sum() >= 3:
            return wider
    return corners


def full_detail(frame, corners, *, limit=None):
    # Preserve the pixels the sensor supplied. Only OCR needs a 672 by 936 input.
    edges = np.linalg.norm(corners - np.roll(corners, 1, axis=0), axis=1)
    h = max(128, round(float(max(edges[0], edges[2]))))
    if limit:
        h = min(h,limit)
    w = round(h * WIDTH / HEIGHT)
    target = np.float32([[0, 0], [w-1, 0], [w-1, h-1], [0, h-1]])
    return cv.warpPerspective(frame, cv.getPerspectiveTransform(corners, target),
                              (w, h), flags=cv.INTER_CUBIC)


def captured(crop):
    ok, data = cv.imencode(".jpg", crop, [cv.IMWRITE_JPEG_QUALITY, 99])
    if not ok:
        raise ValueError("Cannot encode camera frame")
    return data.tobytes()


def inspect_frame(key, step, timestamp, frame):
    with camera_lock:
        now = monotonic()
        for old, (_, last) in list(sessions.items()):
            if now - last > 600:
                sessions.pop(old)
        if step == "set":
            if len(sessions) >= 8:
                raise OverflowError("Camera slots busy")
            detector = MatDetector()
            if detector.detect(frame).state in ("card", "multiple", "blurred"):
                return dict(state="occupied")
            detector.calibrate(frame)
            sessions[key] = CaptureTracker(detector), now
            return dict(state="ready")
        if step not in ("resume", "feed", "guide") or key not in sessions:
            raise LookupError("Set the empty mat again")
        tracker, _ = sessions[key]
        if step == "guide":
            if tracker.locked_id:
                return dict(state="held")
            # A manual assist in automatic mode still needs a verified gap.
            sessions[key] = CaptureTracker(tracker.detector, locked_id="guide"), now
            return captured(frame)
        if step == "resume":
            tracker.resume()
        sessions[key] = tracker, now
        event = tracker.feed(frame, timestamp)
        if event.state != "captured":
            return dict(state=event.state)
        # This is the same stable presentation. Use the current frame's
        # coordinates, not coordinates from a different frame in the burst.
        corners = tracker.detector.last.corners
    return captured(full_detail(frame, _include_printed_edges(frame, corners)))


@lru_cache(maxsize=1)
def reader(database):
    from .reader_runtime import ensure_reader
    ensure_reader()
    from .ocr import CameraReader, warm_reader
    from .retrieval import PrintingIndex
    from .symbols import SymbolIndex
    return CameraReader(PrintingIndex.open(database), SymbolIndex.open(database),
                        warm_reader(acceleration=False))


@lru_cache(maxsize=1)
def vision_reader(database):
    from .vision import VisionReader
    return VisionReader(reader(database), model_path(ARTWORK), database)


def invalidate():
    """The next request reopens printing metadata, symbols and visual references."""
    with reader_lock:
        vision_reader.cache_clear()
        reader.cache_clear()
        combined.cache_clear()


def current_vision(database):
    engine = vision_reader(database)
    engine.model = combined(Path(database), ARTWORK)
    engine.title_model = combined(Path(database), TITLES)
    return engine


def prepare(database):
    with reader_lock:
        engine = current_vision(database)
        return {"illustrations":len(engine.model.ids) if engine.model else 0,
                "titles":len(engine.title_model.ids) if engine.title_model else 0}


def _card_in_guide(frame, outline=None):
    points = _guide_points(frame)
    if points is None:
        return None
    if outline is not None:
        outline[:] = points / np.float32(frame.shape[:2][::-1])
    return full_detail(frame, points)


def _guide_preview(frame):
    scale = min(1., 650 / max(frame.shape[:2]))
    if scale == 1.:
        return frame, scale
    return cv.resize(frame, None, fx=scale, fy=scale, interpolation=cv.INTER_AREA), scale


def _guide_points(frame):
    """Find a smaller card within an uncalibrated manual guide, without requiring four corners."""
    sample, scale = _guide_preview(frame)
    rows, cols = sample.shape[:2]
    rim = np.concatenate((sample[0],sample[-1],sample[:,0],sample[:,-1]))
    color = np.uint8(np.median(rim,axis=0))
    # OpenCV applies a per-channel scalar without materializing a full
    # background image or reducing a large interleaved NumPy array.
    b, g, r = cv.split(cv.absdiff(sample, tuple(map(int, color)) + (0,)))
    delta = cv.max(cv.max(b, g), r)
    for threshold in (8, 23, 46):
        mask = np.uint8(delta > threshold)*255
        mask = cv.morphologyEx(mask,cv.MORPH_OPEN,np.ones((5,5),np.uint8))
        # Give the closing operation space outside the guide. Otherwise a
        # nearby tilted corner spreads along the border and biases the fit.
        mask = cv.copyMakeBorder(mask,10,10,10,10,cv.BORDER_CONSTANT,value=0)
        mask = cv.morphologyEx(mask,cv.MORPH_CLOSE,np.ones((19,19),np.uint8))[10:-10,10:-10]
        contours, _ = cv.findContours(mask,cv.RETR_EXTERNAL,cv.CHAIN_APPROX_SIMPLE)
        large = [c for c in contours if cv.contourArea(c) > rows*cols*.10]
        if not large:
            large = [c for c in contours if cv.contourArea(c) > rows*cols*.07]
        if len(large)!=1:
            continue
        rect = cv.minAreaRect(large[0])
        short, long = sorted(rect[1])
        # A tilted dark card can lose a rounded corner or part of its black
        # border against the mat. Require a close aspect ratio for that case.
        tilt = abs((rect[2]+45) % 90 - 45)
        tilted = 3 <= tilt <= 24 and .68 <= short/long <= .75
        area = short*long/(rows*cols)
        if area <= .15:
            # At wide camera settings a single card may span just a third
            # of the guide. Avoid cropping an off-center desk item or an
            # inset landscape illustration as though it were a small card.
            cx, cy = rect[0]
            _, _, width, height = cv.boundingRect(large[0])
            if (area <= .085 or height <= width or not .68 <= short/long <= .75
                    or abs(cx/cols-.5) > .13 or abs(cy/rows-.5) > .13
                    or sum(cv.contourArea(c) > rows*cols*.07 for c in contours) != 1):
                continue
        if not (.65 <= short/long <= .77 and area < .82
                and cv.contourArea(large[0]) > (.87 if tilted else .91)*short*long):
            continue
        points = _order(cv.boxPoints(rect))
        clearance = -round(min(cols, rows)*.015) if tilted else 2
        if np.any(points < clearance) or np.any(points >= (cols-clearance,rows-clearance)):
            continue
        return points / scale
    return None


def review_regions(outline, result):
    """Map detail shortcuts back to the original JPEG without resampling it."""
    layout = result.get("layout", {})
    title = layout.get("title",.075)
    if "footer" in layout:
        left,bottom = layout["footer"]
        scale = np.clip((bottom-title)/.875, .4, 1.08)
    else:
        scale = np.clip((.5-title)/.425, .45, 1.)
        left,bottom = .5-.435*scale, title+.875*scale
    leading = (result.get("candidates") or [{}])[0]
    # Class and Saga layouts put their type line near the bottom of the frame.
    symbol_y = .893 if leading.get("layout") in {"class", "saga"} else .59
    regions = {
        "title":(left+.41*scale,title,.92*scale),
        "symbol":(left+.81*scale,title+(symbol_y-.075)*scale,.21*scale),
        "footer":(left+.095*scale,bottom,.32*scale),
    }
    if layout.get("mark"):
        mx,my,mw = {"list":(.038,.95,.17),"planeswalkerstamped":(.856,.47,.24),
                    "datestamped":(.50,.50,.91)}[layout["mark"]]
        regions["mark"] = (left+(mx-.065)*scale,title+(my-.075)*scale,mw*scale)
    rotated = result.get("rotation") == 180
    # The viewer displays an inverted capture upright, including its padding.
    corners = 1-np.roll(outline,2,axis=0) if rotated else outline
    transform = cv.getPerspectiveTransform(np.float32([[0,0],[1,0],[1,1],[0,1]]),corners)
    points = np.float32([[x,y] for x,y,_ in regions.values()])
    centers = cv.perspectiveTransform(points[None],transform)[0]
    extent = np.linalg.norm(corners[1]-corners[0])
    return {key:[round(float(np.clip(x,0,1)),5),round(float(np.clip(y,0,1)),5),
                 round(float(extent*regions[key][2]),5)]
            for key,(x,y) in zip(regions,centers)}


def identify(database, crop, *, include_appearance=False):
    outline = np.float32([[0,0],[1,0],[1,1],[0,1]])
    # Reuse the guide thumbnail for the texture check on high-resolution
    # captures. Printing verification and the physical footer use the original.
    preview, scale = _guide_preview(crop)
    framed = _guide_points(preview) if min(crop.shape[:2]) >= 160 else None
    if framed is not None:
        framed = framed / scale
        outline[:] = framed / np.float32(crop.shape[:2][::-1])
    from .fast import recognize, texture_count
    detail = texture_count(preview)
    if detail < 40:
        return dict(status="unresolved", reason="no_card_detail", candidates=[],
                    candidate_count=0, evidence="empty", regions={})
    with reader_lock:
        vision = current_vision(database)
        quick = recognize(vision,crop,outline,framed is not None)
        if quick:
            result, points, upright = quick
            outline[:] = points / np.float32(crop.shape[:2][::-1])
        else:
            # Only the fallback needs to warp the full native resolution.
            native = full_detail(crop, framed) if framed is not None else crop
            scaled = cv.resize(native, (WIDTH, HEIGHT), interpolation=(
                cv.INTER_AREA if native.shape[0] >= HEIGHT else cv.INTER_CUBIC))
            original = vision.reader.identify(scaled)
            result = vision.review(native, original)
            # A featureless hand or stand can resemble one small patch of art.
            # Still allow names supported by printing details or the title.
            if result.get("evidence") == "art" and detail < 100:
                return dict(status="unresolved", reason="no_card_detail", candidates=[],
                            candidate_count=0, evidence="empty", regions={})
            upright = native[::-1,::-1] if result.get("rotation")==180 else native
        if include_appearance and vision.model:
            result["appearance"] = vision.model.appearance(upright)
    # On a tiny, tightly framed photo a second perspective warp can
    # blur a two-pixel star. Check the original capture in reading order
    # when it shows the same card and the first check was inconclusive.
    camera_finish(result, upright)
    if (quick and not result.get("finish") and upright.shape[1] < 185
            and upright.shape[1] < crop.shape[1] <= upright.shape[1] * 1.35
            and .65 < crop.shape[1] / crop.shape[0] < .79):
        source = crop[::-1, ::-1] if result.get("rotation") == 180 else crop
        camera_finish(result, source)
    result["regions"] = review_regions(outline, result)
    return result

