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
