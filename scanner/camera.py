"""Geometry and quality checks for one browser camera frame. All arrays are BGR uint8."""
from dataclasses import dataclass

import cv2 as cv
import numpy as np


WIDTH, HEIGHT = 672, 936
_TARGET = np.float32([[0, 0], [WIDTH-1, 0], [WIDTH-1, HEIGHT-1], [0, HEIGHT-1]])


@dataclass(slots=True)
class View:
    state: str
    corners: np.ndarray | None = None
    crop: np.ndarray | None = None
    quality: float = 0.0
    signature: np.ndarray | None = None


def _order(points):
    """Short edge first, preserving winding even when the card is sideways."""
    points = np.float32(points).reshape(4, 2)
    if cv.contourArea(points, oriented=True) < 0:
        points = points[::-1]
    sides = np.linalg.norm(points - np.roll(points, -1, axis=0), axis=1)
    if sides[0] + sides[2] > sides[1] + sides[3]:
        points = np.roll(points, -1, axis=0)
    # Opposite short edges are either top/bottom or left/right. OCR can flip 180.
    mid_delta = points[0] + points[1] - points[2] - points[3]
    if mid_delta[np.argmax(np.abs(mid_delta))] > 0:
        points = np.roll(points, 2, axis=0)
    return np.ascontiguousarray(points)


def _quad(contour, area, w, h, *, require_margin=True):
    if cv.contourArea(contour) < area:
        return None
    perimeter = cv.arcLength(contour, True)
    approx = cv.approxPolyDP(contour, perimeter * .025, True)
    if len(approx) != 4 or not cv.isContourConvex(approx):
        return None
    points = _order(approx)
    sides = np.roll(points, -1, axis=0) - points
    lengths = np.linalg.norm(sides, axis=1)
    # The inner frame can look like a complete card when the physical border
    # has already left the camera. Require clearance for that border.
    pad = max(3, .045 * lengths.min())
    if require_margin and (np.any(points < pad) or np.any(points >= (w - pad, h - pad))):
        return None
    if lengths.min() < 80 or np.min(lengths / np.roll(lengths, 2)) < .60:
        return None
    ratio = (lengths[0] + lengths[2]) / (lengths[1] + lengths[3])
    if not .57 <= ratio <= .84:
        return None
    directions = sides / lengths[:, None]
    if np.max(np.abs((directions * np.roll(directions, 1, axis=0)).sum(axis=1))) > .42:
        return None
    return points


def _refine(contour, points):
    # Rounded corners are unreliable sample locations. Fit the central part of
    # each long straight border and intersect lines instead of using corner pixels.
    xy = contour.reshape(-1, 2).astype(np.float32)
    lines = []
    for start, end in zip(points, np.roll(points, -1, axis=0)):
        delta = end - start
        offsets = xy - start
        t = (offsets @ delta) / (delta @ delta)
        mask = (t > .12) & (t < .88) & (np.linalg.norm(offsets - t[:, None] * delta, axis=1) < 8)
        if mask.sum() < 12:
            return None
        vx, vy, x, y = cv.fitLine(xy[mask], cv.DIST_HUBER, 0, .01, .01).ravel()
        lines.append([-vy, vx, x * vy - y * vx])
    corners = np.cross(np.roll(lines, 1, axis=0), lines)
    if np.any(np.abs(corners[:, 2]) < .3):
        return None
    result = np.float32(corners[:, :2] / corners[:, 2:])
    return result if np.max(np.abs(result - points)) < 12 else None


def rectify(frame, corners):
    return cv.warpPerspective(frame, cv.getPerspectiveTransform(corners, _TARGET),
                              (WIDTH, HEIGHT), flags=cv.INTER_LINEAR, borderMode=cv.BORDER_REPLICATE)


def _thumbnail(frame):
    return cv.resize(frame, (96, 72), interpolation=cv.INTER_AREA)


def _quality(crop):
    gray = cv.cvtColor(cv.resize(crop, (336, 468), interpolation=cv.INTER_AREA), cv.COLOR_BGR2GRAY)
    inside = gray[18:-18, 18:-18]
    lap = cv.Laplacian(inside, cv.CV_32F)
    focus = float(lap.var())
    # Reject blank rectangles and defocused cards, even when the border is sharp.
    detail = float((np.abs(lap) > 18).mean())
    if focus < 45 or detail < .015 or inside.std() < 12:
        return 0.0
    return focus * min(1.0, detail * 10)


def signature(crop):
    small = cv.resize(crop, (36, 50), interpolation=cv.INTER_AREA)[3:-3, 3:-3]
    signal = small.astype(np.float32)
    signal -= signal.mean(axis=(0, 1))
    return signal / max(float(np.linalg.norm(signal)), 1.0)


def similarity(first, second):
    """Photometric agreement with either orientation, independent of metadata."""
    return max(float((first * second).sum()), float((first * second[::-1, ::-1]).sum()))


class CardDetector:
    """Detect on a bounded preview, rectify only the selected card at source resolution."""

    def __init__(self, minimum_area=.085, preview_size=800):
        if not 0 < minimum_area < 1 or preview_size < 320:
            raise ValueError("Invalid detection limits")
        self.minimum_area = minimum_area
        self.preview_size = preview_size
        self._mat = None

    def calibrate(self, empty):
        """Sample the empty scan area. Detection failure alone never means empty."""
        if (not isinstance(empty, np.ndarray) or empty.dtype != np.uint8 or empty.ndim != 3
                or empty.shape[2] != 3 or min(empty.shape[:2]) < 128):
            raise ValueError("Expected a BGR frame of an empty mat")
        self._mat = _thumbnail(empty)
        self._uniform = float(self._mat.std(axis=(0, 1)).max()) <= 7
        self._mat_color = self._mat.mean(axis=(0, 1))

    def _mat_outlines(self, preview, sample):
        # On a dark mat the inner frame can have far more contrast than the outer
        # border. A low-noise background gives us a second, independent outline.
        if self._mat is None or not self._uniform:
            return []
        # Use the perimeter for exposure compensation. The card itself may
        # occupy most of the center and must never update the calibration.
        rim = np.concatenate((sample[0], sample[-1], sample[1:-1, 0], sample[1:-1, -1]))
        drift = np.clip(np.median(rim, axis=0) - self._mat_color, -15, 15)
        adjusted = cv.add(self._mat, tuple(float(n) for n in drift) + (0.,))
        base = cv.resize(adjusted, (preview.shape[1], preview.shape[0]))
        delta = cv.absdiff(cv.GaussianBlur(preview, (3, 3), 0), base)
        blue, green, red = cv.split(delta)
        diff = cv.max(blue, cv.max(green, red))
        threshold = max(4, min(22, float(self._mat_color.mean()) / 5))
        mask = cv.threshold(diff, threshold, 255, cv.THRESH_BINARY)[1]
        mask = cv.morphologyEx(mask, cv.MORPH_CLOSE, np.ones((9, 9), np.uint8))
        return cv.findContours(mask, cv.RETR_EXTERNAL, cv.CHAIN_APPROX_NONE)[0]

    def _aligned_clear(self, sample):
        # A textured playmat shifted slightly by a bump can still verify a
        # clear area. Register to the original calibration, never to a held card.
        region = sample[3:-3, 3:-3]
        scores = cv.matchTemplate(self._mat, region, cv.TM_CCOEFF_NORMED)
        _, score, _, (x, y) = cv.minMaxLoc(scores)
        if score < .92 or not (0 < x < 6 and 0 < y < 6):
            return False

        def fraction(left, mid, right):
            return .5 * (right - left) / max(1e-6, 2 * mid - left - right)

        ox = fraction(scores[y, x-1], score, scores[y, x+1])
        oy = fraction(scores[y-1, x], score, scores[y+1, x])
        h, w = region.shape[:2]
        center = (x + ox + (w-1)/2, y + oy + (h-1)/2)
        matched = cv.getRectSubPix(self._mat, (w, h), center)
        diff = region.astype(np.int16) - matched
        drift = np.clip(np.median(diff, axis=(0, 1)), -15, 15)
        return float(np.any(np.abs(diff - drift) > 22, axis=2).mean()) < .012

    def _clear(self, sample):
        if self._mat is None:
            return False
        # A blackout on a dark mat (or saturated glare on a light one) can
        # otherwise pass the exposure-drift tolerance and release a held card.
        gray = cv.cvtColor(sample, cv.COLOR_BGR2GRAY)
        if np.count_nonzero((gray > 7) & (gray < 248)) < .012 * gray.size:
            return False
        diff = sample.astype(np.int16) - self._mat
        drift = np.clip(np.median(diff, axis=(0, 1)), -15, 15)
        changed = np.any(np.abs(diff - drift) > 22, axis=2)
        coverage = changed.mean()
        if coverage < .003:
            return True
        # Limit tolerated movement to one compact peripheral patch. A long
        # sliver of a card sliding off-screen must keep the lock, even if thin.
        if coverage < min(.04, self.minimum_area * .45) and changed[6:-6, 8:-8].mean() < .003:
            ys, xs = np.where(changed)
            return np.ptp(ys) < .40 * changed.shape[0] and np.ptp(xs) < .40 * changed.shape[1]
        if coverage < .012:
            return True
        return not self._uniform and self._aligned_clear(sample)

    def detect(self, frame):
        if (not isinstance(frame, np.ndarray) or frame.dtype != np.uint8 or frame.ndim != 3
                or frame.shape[2] != 3 or min(frame.shape[:2]) < 128):
            return View("invalid")
        sample = _thumbnail(frame) if self._mat is not None else None
        if self._clear(sample):
            return View("clear")
        scale = min(1., self.preview_size / max(frame.shape[:2]))
        preview = cv.resize(frame, None, fx=scale, fy=scale, interpolation=cv.INTER_AREA) if scale < 1 else frame
        h, w = preview.shape[:2]
        gray = cv.cvtColor(preview, cv.COLOR_BGR2GRAY)
        blurred = cv.GaussianBlur(gray, (5, 5), 0)
        edges = cv.Canny(blurred, 25, 70)
        edges = cv.morphologyEx(edges, cv.MORPH_CLOSE, np.ones((3, 3), np.uint8))
        outlines, _ = cv.findContours(edges, cv.RETR_LIST, cv.CHAIN_APPROX_NONE)
        outlines = [*outlines, *self._mat_outlines(preview, sample)]
        minimum = h * w * self.minimum_area
        best, fitted, outer_area = None, False, 0.
        for contour in sorted(outlines, key=cv.contourArea, reverse=True):
            if cv.contourArea(contour) < minimum:
                break
            points = _quad(contour, minimum, w, h)
            if points is None:
                continue
            if best is None:
                outer_area = cv.contourArea(contour)
                adjusted = _refine(contour, points)
                fitted = adjusted is not None
                best = adjusted if fitted else points
            elif cv.pointPolygonTest(best, tuple(map(float, points.mean(axis=0))), False) < 0:
                return View("multiple")
            elif not fitted and cv.contourArea(contour) >= .98 * outer_area:
                # A bit of background texture may stick to one side of the
                # outer edge. Try its matching contour before accepting rough
                # corners. Never substitute the smaller inner card frame.
                adjusted = _refine(contour, points)
                if adjusted is not None:
                    best, fitted = adjusted, True
        if best is None:
            return View("obstructed")
        corners = np.float32((best + .5) / scale - .5)
        crop = rectify(frame, corners)
        quality = _quality(crop)
        if not quality:
            return View("blurred", corners)
        return View("card", corners, crop, quality, signature(crop))
