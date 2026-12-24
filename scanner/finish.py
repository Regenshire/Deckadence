"""Physical finish evidence, independent of the chosen printing and quantity."""
import cv2 as cv
import numpy as np


def printed_separator(crop):
    """Read the mark between a three-character set code and the language code.

    Coordinates are for a rectified 672 x 936 frame. Require an isolated bright
    component at the expected baseline, with legible glyphs on both sides. An
    inconclusive dot/star distinction is safer left unset.
    """
    row = cv.cvtColor(crop[888:911, 40:125], cv.COLOR_BGR2GRAY)
    low, high = np.percentile(row, [20, 96])
    if low > 92 or high - low < 90:
        return None
    mask = (row > low + .50 * (high - low)).astype(np.uint8)
    if mask[:, :32].sum() < 42 or mask[:, -17:].sum() < 28:
        return None
    _, _, stats, centers = cv.connectedComponentsWithStats(mask)
    picks = []
    for (x, y, w, h, size), (cx, cy) in zip(stats[1:], centers[1:]):
        if not (42 <= cx <= 52 and 7 <= cy <= 14):
            continue
        if y < 2 or y + h >= 22 or mask[:, x-2:x].any() or mask[:, x+w:x+w+2].any():
            continue
        if 3 <= w <= 5 and 3 <= h <= 5 and 7 <= size <= 20:
            picks.append("bullet")
        elif 7 <= w <= 13 and 7 <= h <= 12 and 30 <= size <= 80 and size < .81 * w * h:
            picks.append("star")
    return picks[0] if len(picks) == 1 else None


def finish_evidence(result, crop, alternate=None):
    """Only an uncontradicted single-finish printing gets a determined finish.

    The separator distinguishes ordinary from premium on supported layouts.
    An OCR glyph and a pixel shape describe the same symbol, not two votes.
    """
    footer = result["footer"]
    code = footer.get("set_code") or ""
    readings = []
    if len(code) == 3:
        for image in (crop, alternate):
            if image is not None:
                readings.append(printed_separator(image))
    observed = {value for value in readings if value}
    marker = footer.get("premium_marker")
    confidence = result.get("ocr", {}).get("set_line", {}).get("score", 1.)
    if marker is not None and confidence >= .90:
        observed.add("star" if marker else "bullet")
    item = result["candidates"][0] if result["status"] in ("matched", "confirmed") else {}
    options = tuple(item.get("finishes", ()))
    info = dict(status="unknown", finish=None, allowed=options, separator=None, views=readings)
    if len(observed) > 1 or "premium_marker" in footer.get("conflicting_fields", []):
        return dict(info, status="review", reason="inconsistent_separator")
    if observed:
        info["separator"] = next(iter(observed))
    if not item:
        return dict(info, reason="printing_unresolved")
    if not options:
        return dict(info, reason="no_finish_metadata")
    compatible = options
    if info["separator"]:
        regular = info["separator"] == "bullet"
        compatible = tuple(f for f in options if (f == "nonfoil") == regular)
    if not compatible:
        return dict(info, status="review", reason="metadata_conflict")
    if len(options) == 1:
        return dict(info, status="determined", reason="single_finish", finish=options[0])
    if len(compatible) == 1:
        # Reflections, alternative treatments and special-set footers still need
        # real-camera validation. The hint never authorizes a catalogue write.
        return dict(info, status="suggested", reason="separator", finish=compatible[0])
    if info["separator"]:
        return dict(info, status="review", reason="multiple_premium_treatments")
    return dict(info, reason="no_separator")


def camera_separator(image):
    """Locate the set/language separator in a native, upright camera view.

    Sleeves and loose framing move the footer. Find a row of set letters,
    a smaller isolated mark and two language letters on one baseline.
    Measure the mark relative to the letters, independent of the zoom.
    """
    h, w = image.shape[:2]
    if w < 260 or h < 360:
        return None
    scale = 820 / w
    roi = image[round(h * .76):round(h * .993), :round(w * .42)]
    gray = cv.cvtColor(roi, cv.COLOR_BGR2GRAY)
    if w != 820:
        gray = cv.resize(gray, None, fx=scale, fy=scale,
                         interpolation=cv.INTER_CUBIC if scale > 1 else cv.INTER_AREA)
    # Remove slowly varying glare from clear plastic without erasing the ink.
    bright = cv.subtract(gray, cv.GaussianBlur(gray, (0, 0), 6))
    readings = set()
    for threshold in (36, 59, 24, 85):
        _, labels, stats, centers = cv.connectedComponentsWithStats(np.uint8(bright > threshold))
        x, y, width, height, area = stats.T
        cx, cy = centers.T
        chars = np.flatnonzero((height >= 7) & (height <= 22) & (width >= 2) &
                               (width <= 22) & (area >= 13))
        marks = np.flatnonzero((cx > 65) & (cx < 260) & (height >= 3) & (height <= 17) &
                               (width >= 3) & (width <= 19) & (area >= 6) &
                               (width >= .7 * height) & (width <= 1.39 * height))
        for k in marks:
            # Keep the nearest three glyphs to the left and two to the right.
            dx = cx[chars] - cx[k]
            near = chars[(np.abs(cy[chars] - cy[k]) < height[chars] * .48) & (np.abs(dx) < 78)]
            if len(near) < 5:
                continue
            near = near[np.argsort(cx[near])]
            left, right = near[cx[near] < cx[k]], near[cx[near] > cx[k]]
            if len(left) < 3 or len(right) < 2:
                continue
            letters = np.r_[left[-3:], right[:2]]
            size = np.median(height[letters])
            if min(height[letters]) < .72 * size or max(height[letters]) > 1.3 * size:
                continue
            pitch = (cx[letters] - cx[k]) / size
            if max(abs(pitch - [-3.42, -2.38, -1.29, 1.16, 2.16])) > .58:
                continue
            if min(-pitch[2], pitch[3]) < .92 or max(-pitch[2], pitch[3]) > 1.72:
                continue
            if min(x[k] - x[left[-1]] - width[left[-1]], x[right[0]] - x[k] - width[k]) < .11 * size:
                continue
            if abs(cy[k] - (cy[right[0]] + cy[left[-1]]) / 2) > size * .23:
                continue
            # There should be a collector line above the set code, not a
            # bright symbol inside artwork, the artist credit or a mana cost.
            above = chars[(cy[k] - cy[chars] > .97 * size) & (cy[k] - cy[chars] < 2.0 * size)
                          & (cx[chars] > cx[k] - 4.5 * size) & (cx[chars] < cx[k] + 2.2 * size)]
            if len(above) < 2:
                continue
            if max(width[k], height[k]) <= .55 * size:
                readings.add("bullet")
            elif (.64 * size <= min(width[k], height[k]) and max(width[k], height[k]) <= 1.12 * size
                  and .34 <= area[k] / (width[k] * height[k]) <= .78):
                mark = labels[y[k]:y[k]+height[k], x[k]:x[k]+width[k]] == k
                # A five-point star has a narrow tip, a broad crossbar
                # above the middle, and a filled center.
                upper = mark[:max(1, height[k] // 4)]
                middle = mark[height[k] // 4:(height[k] + 1) // 2]
                if (upper.mean() < .54 and middle.sum(axis=1).max() >= width[k] * .79
                        and mark[height[k] // 2, width[k] // 2]):
                    readings.add("star")
    return next(iter(readings)) if len(readings) == 1 else None


def camera_finish(result, upright):
    """Read the physical copy after either visual matching or OCR."""
    if not result.get("candidates"):
        return
    mark = camera_separator(upright)
    if mark is None:
        return
    # The printed separator belongs to the camera image. Never copy a
    # treatment from the reference artwork, which may show another finish.
    choices = result["candidates"][0].get("finishes") or ()
    if mark == "star":
        detected = "etched" if "etched" in choices and "foil" not in choices else "foil"
    else:
        detected = "nonfoil"
    if choices and detected not in choices:
        return
    result["finish"] = dict(status="suggested", reason="camera_separator", separator=mark,
                            finish=detected, allowed=choices)
