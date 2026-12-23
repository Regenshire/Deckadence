"""Hands-free tracking. A capture ID belongs to a physical presentation, never to OCR."""
from collections import deque
from dataclasses import dataclass
import math
from uuid import uuid4

import cv2 as cv
import numpy as np

from .camera import CardDetector, similarity


# One nanosecond in milliseconds for exact media-time boundaries at fractional frame periods.
_TIME_EPSILON_MS = 1e-6


@dataclass(frozen=True, slots=True)
class TrackingPolicy:
    stable_frames: int = 3
    stable_ms: int = 95
    clear_frames: int = 3
    clear_ms: int = 100
    maximum_gap_ms: int = 250
    allow_slides: bool = True

    def __post_init__(self):
        if (self.stable_frames < 2 or self.clear_frames < 2 or self.maximum_gap_ms <= 0
                or min(self.stable_ms, self.clear_ms) <= 0):
            raise ValueError("Tracking requires multiple distinct frames and elapsed time")


@dataclass(slots=True)
class Event:
    state: str
    capture_id: str | None = None
    crop: np.ndarray | None = None
    alternate: np.ndarray | None = None


def _small_gray(frame):
    scale = min(1., 544 / max(frame.shape[:2]))
    small = cv.resize(frame, None, fx=scale, fy=scale, interpolation=cv.INTER_AREA)
    return cv.cvtColor(small, cv.COLOR_BGR2GRAY), scale


def _features(orb, image, corners):
    mask = np.zeros(image.shape, np.uint8)
    cv.fillConvexPoly(mask, np.int32(corners), 255)
    keypoints, descriptors = orb.detectAndCompute(image, mask)
    return np.float32([p.pt for p in keypoints]), descriptors


def _translation(source, observed, width):
    """Find independently moving texture consistent with a mostly flat slide."""
    src, a = source
    dst, b = observed
    if a is None or b is None or len(b) < 2:
        return None
    pairs = cv.BFMatcher(cv.NORM_HAMMING).knnMatch(a, b, k=2)
    good = [one for one, two in pairs if one.distance < .74 * two.distance and one.distance < 55]
    if len(good) < 9:
        return None
    matching = np.float32([src[m.queryIdx] for m in good])
    positions = np.float32([dst[m.trainIdx] for m in good])
    transform, inliers = cv.estimateAffinePartial2D(matching, positions, ransacReprojThreshold=3)
    if transform is None or inliers.sum() < 9:
        return None
    valid = inliers.ravel().astype(bool)
    if np.ptp(matching[valid], axis=0).max() < width * .20:
        return None
    if np.linalg.norm(transform[:, :2] - np.eye(2)) > .28:
        return None
    return np.median(positions[valid] - matching[valid], axis=0)


def _same_art(old, new, bounds, width):
    # Shared frame decorations, mana glyphs and expansion symbols often match
    # across unrelated cards. Only use the interior to veto a replacement.
    points, descriptors = old
    if descriptors is None:
        return False
    unit = np.float32([[0, 0], [1, 0], [1, 1], [0, 1]])
    transform = cv.getPerspectiveTransform(bounds, unit)
    x, y = cv.perspectiveTransform(points[:, None], transform).reshape(-1, 2).T
    inside = (x > .12) & (x < .88) & (y > .155) & (y < .51)
    art = (points[inside], descriptors[inside])
    return _translation(art, new, width) is not None


def _verified_slide(previous, history, current):
    """Require a frame with both the stationary old card and a translated new card."""
    old_image, old_bounds = previous
    new_image, new_bounds = current
    if old_image.shape != new_image.shape:
        return False
    width = np.linalg.norm(old_bounds[1] - old_bounds[0])
    if np.linalg.norm(old_bounds.mean(axis=0) - new_bounds.mean(axis=0)) > width * .45:
        return False
    orb = cv.ORB_create(nfeatures=650, edgeThreshold=10, fastThreshold=14)
    old = _features(orb, old_image, old_bounds)
    new = _features(orb, new_image, new_bounds)
    # Ordinary rotation, relighting or shaking of the same face must not rearm.
    if _same_art(old, new, old_bounds, width):
        return False
    for _, image in reversed(history):
        if image.shape != old_image.shape:
            continue
        observed = _features(orb, image, old_bounds)
        stationary = _translation(old, observed, width)
        if stationary is None or np.linalg.norm(stationary) > .10 * width:
            continue
        movement = _translation(new, observed, width)
        if movement is not None and .20 * width < np.linalg.norm(movement) < 1.10 * width:
            return True
    return False


def _stable(first, latest):
    if similarity(first.signature, latest.signature) < .925:
        return False
    width = np.linalg.norm(first.corners[1] - first.corners[0])
    return np.max(np.linalg.norm(first.corners - latest.corners, axis=1)) <= .024 * width


class CaptureTracker:
    """One tracker per video source. Feed presentation timestamps in milliseconds.

    'captured' is a staging request. A consumer should signal success only after
    durably storing the crop with this exact ID. Retry storage with the same event.
    """
    def __init__(self, detector=None, policy=None, *, locked_id=None):
        self.detector = detector or CardDetector()
        self.policy = policy or TrackingPolicy()
        self.locked_id = locked_id
        self._held = None
        self._last_face = None
        self._time = None
        self._history = deque(maxlen=14)
        self._reset_transient()

    def _reset_transient(self):
        self._history.clear()
        self._first = self._best = None
        self._good = self._clear = 0
        self._start = 0

    def resume(self):
        """A new media timeline does not prove that the previous card left."""
        self._reset_transient()
        self._last_face = None
        self._time = None

    def feed(self, frame, timestamp_ms):
        if not math.isfinite(timestamp_ms) or timestamp_ms < 0:
            return Event("invalid")
        if self._time is not None:
            if timestamp_ms <= self._time:
                return Event("stale", self.locked_id)
            if timestamp_ms - self._time > self.policy.maximum_gap_ms:
                self._reset_transient()
        self._time = timestamp_ms
        view = self.detector.detect(frame)
        p = self.policy
        if view.state == "clear":
            self._good = 0
            self._first = self._best = None
            if not self._clear:
                self._start = timestamp_ms
            self._clear += 1
            if self._clear >= p.clear_frames and timestamp_ms - self._start + _TIME_EPSILON_MS >= p.clear_ms:
                self._held = self._last_face = self.locked_id = None
                self._history.clear()
            return Event("clearing" if self.locked_id else "ready", self.locked_id)
        self._clear = 0
        if view.state == "card" and self.locked_id:
            same = self._held is not None and similarity(self._held, view.signature) > .90
            if same and p.allow_slides and self._last_face is None:
                # Resume tracking only after reacquiring the same physical face.
                # A cold restart without a signature still requires an empty mat.
                gray, scale = _small_gray(frame)
                self._last_face = (gray, view.corners * scale)
            if same or self._last_face is None or not p.allow_slides:
                self._reset_transient()
                return Event("held", self.locked_id)
        slide = bool(p.allow_slides and self._last_face is not None and self.locked_id)
        if slide and view.state != "invalid":
            while self._history and timestamp_ms - self._history[0][0] > 750:
                self._history.popleft()
            self._history.append((timestamp_ms, _small_gray(frame)[0]))
        if view.state != "card":
            self._first = self._best = None
            self._good = 0
            return Event(view.state, self.locked_id)
        if not self._good or not _stable(self._first, view):
            self._first = self._best = view
            self._start = timestamp_ms
            self._good = 1
        else:
            self._good += 1
            if view.quality > self._best.quality:
                self._best = view
        if self._good < p.stable_frames or timestamp_ms - self._start + _TIME_EPSILON_MS < p.stable_ms:
            return Event("stabilizing", self.locked_id)

        if p.allow_slides:
            gray, scale = _small_gray(frame)
            current = (gray, view.corners * scale)
            if slide:
                prior = [row for row in self._history if row[0] < self._start]
                if not prior or not _verified_slide(self._last_face, prior, current):
                    self._history.clear()
                    return Event("clear_required", self.locked_id)
            self._last_face = current
        # Keep at most one distinct backup frame, from the same stable interval.
        # Unchanged frames need no extra storage or inference.
        alternate = self._first if self._best is not self._first else view
        backup = None
        if alternate is not self._best and cv.norm(alternate.crop, self._best.crop, cv.NORM_L1) > 2 * view.crop.size:
            backup = alternate.crop
        event = Event("captured", uuid4().hex, self._best.crop, backup)
        self.locked_id = event.capture_id
        self._held = self._best.signature
        self._reset_transient()
        return event
