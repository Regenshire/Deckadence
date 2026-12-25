"""Physical finish evidence, independent of the chosen printing and quantity."""
from functools import lru_cache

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


@lru_cache(maxsize=1)
def _footer_templates():
    # Mean contrast of 32 reference footers on a 32 x 13 grid. Only the
    # letter spacing and number placement matter. Use a neutral
    # center mark so alignment works for both a star and a dot.
    guide = np.array([list(row) for row in (
        "13432122233322332233223321110000",
        "24543233345433332344334322221000",
        "24443233444433332334334322221000",
        "24543233345433322344334322221000",
        "12332122233322211233223211110000",
        "01110011011111100011111100000000",
        "11221111111211000000122211111000",
        "24543343234442001101355335332100",
        "25543344334442015521365346653100",
        "25543344334442015621465335664100",
        "24543344334442002211355333343100",
        "11221122111211000000122211111000",
        "00000000000000000000000000000000",
    )], dtype=np.uint8)

    # Older showcase frames use just the collector digits on the
    # first line, followed by open space before the rarity.
    short = guide.copy()
    short[:5, 11:29] = 0
    short[:5, :11] = guide[:5, 6:17]
    # The narrow J and open space below the P move the apparent
    # separator when the language is JP. Only try this pattern when
    # the main template is a poor fit.
    japanese = guide.copy()
    japanese[6:12, 20:30] = np.array([list(row) for row in (
        "0033355410", "0044354410", "1144364200",
        "1452341000", "1221110000", "0000000000",
    )], dtype=np.uint8)
    return tuple(tuple(cv.resize(template, (round(87 * r), round(35 * r)), interpolation=cv.INTER_CUBIC)
                       for r in (.46, .49, .53, .57, .61, .65)) for template in (guide, short, japanese))


@lru_cache(maxsize=1)
def _promo_letters():
    # P and R share the stem and bowl. Compare both hypotheses under
    # matching blur so a faint diagonal leg cannot turn a rare into a promo.
    p = np.array([list(row) for row in (
        "00000000000000", "00012222110000", "00146777642000", "00169888995100",
        "00169522478400", "00179300048510", "00179300158510", "00169644598300",
        "00169999874100", "00169655421000", "00179300000000", "00179400000000",
        "00157410000000", "00022100000000", "00000000000000", "00000000000000",
    )], dtype=np.uint8)
    r = p.copy()
    r[8:14, 7:] = np.array([list(row) for row in (
        "9996200", "5884100", "1487200", "0169620", "0026730", "0001210",
    )], dtype=np.uint8)
    return tuple((letter, cv.GaussianBlur(letter, (7, 7), 1.35))
                 for letter in (p * 26, r * 26))


def _has_promo_letter(gray, cx, cy, r, score):
    if score < .59:
        return False
    transform = np.float32([[r, 0, cx - 49*r], [0, r, cy - 28*r]])
    glyph = cv.warpAffine(gray, transform, (20, 22), flags=cv.INTER_LINEAR | cv.WARP_INVERSE_MAP)
    positive, rare = _promo_letters()

    def match(template):
        return cv.minMaxLoc(cv.matchTemplate(glyph, template, cv.TM_CCOEFF_NORMED))[1]

    peak = max(map(match, positive))
    return peak >= .91 and peak >= max(map(match, rare)) + .045


def _footer_alignment(gray, *, promo=False):
    """Locate the two lines together when blur joins the individual letters."""
    if gray.shape[0] < 105:
        return None
    # A thick holder moves the left edge well inside the guide. Leave
    # enough room for the language letters to the right of the mark.
    area = cv.resize(gray[55:, :295], None, fx=.5, fy=.5, interpolation=cv.INTER_AREA)
    area = cv.GaussianBlur(area, (5, 5), .8)
    best = None
    regular, short, japanese = _footer_templates()
    for template in regular:
        _, score, _, (x, y) = cv.minMaxLoc(cv.matchTemplate(area, template, cv.TM_CCOEFF_NORMED))
        if score >= .56 and (best is None or score > best[0]):
            best = score, x, y, *template.shape
    if best is None or best[0] < .70:
        for template in japanese:
            _, score, _, (x, y) = cv.minMaxLoc(cv.matchTemplate(area, template, cv.TM_CCOEFF_NORMED))
            if score >= .68 and (best is None or score > best[0]):
                best = score, x, y, *template.shape
        # With fewer digits the artist credit can look like a second
        # set code. Only search near the separator on a fitted card.
        for template in short:
            h, w = template.shape
            left = round(53 - w * 46.5 / 87) - 6
            sample = area[:, left:left + w + 12]
            _, score, _, (x, y) = cv.minMaxLoc(cv.matchTemplate(sample, template, cv.TM_CCOEFF_NORMED))
            if score >= .76 and (best is None or score > best[0]):
                best = score, x + left, y, h, w
    if best is None:
        return None

    # Return the separator center and scale in the 820-wide view.
    _, x, y, h, w = best
    r = 2 * w / 87
    cx = 2 * (x + w * 46.5 / 87) - .5
    cy = 55 + 2 * (y + h * 24.5 / 35) - .5
    # For weak matches require the normal position on a rectified card.
    # A high-confidence P template independently checks its location
    # even on a Japanese footer displaced by the edge of a sleeve.
    if not promo and best[0] < .64 and (abs(cx - 106) > 7 or abs(cy - 232) > 9):
        return None
    if cy + 12 * r >= gray.shape[0]:
        return None
    return cx, cy, r, best[0]


def _aligned_separator(gray, cx, cy, r, score, *, refine=True):
    # Sample the 87 x 35 footer and a few rows of background below it.
    matrix = np.float32([[r, 0, cx - 46 * r], [0, r, cy - 24 * r]])
    patch = cv.warpAffine(gray, matrix, (87, 39), flags=cv.INTER_LINEAR | cv.WARP_INVERSE_MAP)
    # Only sample real background rows when a holder clips the bottom.
    visible = min(39, int((gray.shape[0] - cy) / r) + 24)
    floor = float(patch[34:visible, 2:76].mean())
    language = patch[20:29, 57:76].mean() - floor
    line = patch[17:32]
    letters = (line[:, 2:36].mean() + line[:, 56:76].mean()) * .5 - floor
    if language < 20 or letters < 14:
        return None

    # Blur can give a dot the same apparent diameter as a star. Require
    # a centered, isolated peak, then compare the integrated brightness
    # with one letter, leaving a gap between the two ranges.
    center = cv.GaussianBlur(patch, (5, 5), 1.15)[20:29, 43:50]
    _, peak, _, (px, py) = cv.minMaxLoc(center)
    # Use the two local valleys between letters, allowing for a small
    # offset when the dot occupies just one or two camera pixels.
    profile = patch[19:30, 36:57].mean(axis=0)
    sides = .5 * (profile[:5].min() + profile[-5:].min())
    # Defocus spreads light from the neighboring letters into both
    # gaps. Accept a softer peak only on a well-aligned footer.
    clear = score >= .70
    if not 1 <= py <= 7 or (not clear and not 1 <= px <= 5):
        return None
    contrast = (peak - sides) / language
    ink = (line[:, 40:53].mean() - floor) * 15 / (11 * letters)
    # Foil can also bloom into the horizontal gaps. In a well-aligned
    # sample check that the center still stands out vertically.
    # A large, bright star partly obscures the neutral mark in the
    # alignment template. Require a stronger peak on weaker alignments.
    distinct = score >= .67 and 1.15 < ink < 2.3 and contrast > 1.12
    # A small star next to wide letters (e.g. CMM) can have less total
    # ink but still has a steep peak with dark gaps on both sides.
    isolated = (clear and 1 <= px <= 5 and contrast > 1.5 and sides - floor < .32 * language)
    if (clear or distinct) and (.75 if isolated else .90) < ink < 2.45 and contrast > .63:
        vertical = max(patch[15:18, 43:50].mean(), patch[31:34, 43:50].mean())
        if (peak - vertical) > 1.25 * language and sides - floor < language:
            return "star"
    # On a blurred but well-registered line the neighboring letters
    # bleed into both gaps. A dim isolated peak still indicates a dot
    # if the total ink and the peak brightness are both low.
    if (score >= .75 and .24 < ink < .69 and contrast > .13
            and (peak - floor) < .92 * language and 1 <= px <= 5):
        return "bullet"
    if sides - floor > (.79 if clear else .55) * language:
        return None
    if .88 < ink < 2.45 and contrast > (.73 if clear else .90):
        return "star"
    # A peak cut off at either edge can be the tip of a larger star.
    if 1 <= px <= 5 and .22 < ink < .63 and contrast > (.35 if clear else .50):
        return "bullet"
    if refine and clear and 1.0 < ink < 2.3 and contrast > .35 and 1 <= px <= 5:
        # Heavy defocus can merge a broad star with the letters. Sharpen
        # only after measuring star-sized ink on the original pixels.
        # Keep the same location and require the usual star test to pass.
        sharpened = cv.addWeighted(gray, 2.8, cv.GaussianBlur(gray, (0, 0), 3.5), -1.8, 0)
        if _aligned_separator(sharpened, cx, cy, r, score, refine=False) == "star":
            return "star"
    return None


def _footer_view(image):
    h, w = image.shape[:2]
    scale = 820 / w
    roi = image[round(h * .76):round(h * .993), :round(w * .42)]
    gray = cv.cvtColor(roi, cv.COLOR_BGR2GRAY) if image.ndim == 3 else roi
    if w != 820:
        gray = cv.resize(gray, None, fx=scale, fy=scale,
                         interpolation=cv.INTER_CUBIC if scale > 1 else cv.INTER_AREA)
    return gray


def printed_promo(image):
    """Check for a printed P only when the modern footer can be registered."""
    h, w = image.shape[:2]
    if w < 205 or h < 275:
        return False
    gray = _footer_view(image)
    alignment = _footer_alignment(gray, promo=True)
    if alignment is None:
        return False
    if _has_promo_letter(gray, *alignment):
        return True
    # At a slight tilt the P can sit several pixels above or below the
    # predicted letter box. Accept a retry only when the same two lines
    # align more clearly. The P still has to beat a rare's R.
    x, y, _, strength = alignment
    for angle in (-4, 4):
        view = _tilted_footer(gray, 106, gray.shape[0] - 35, angle)
        fitted = _footer_alignment(view, promo=True)
        if (fitted and fitted[3] >= max(.67, strength + .012)
                and abs(fitted[0] - x) < 6 and abs(fitted[1] - y) < 5
                and _has_promo_letter(view, *fitted)):
            return True
    return False


def _tilted_footer(gray, x, y, angle):
    matrix = cv.getRotationMatrix2D((x, y), angle, 1.)
    return cv.warpAffine(gray, matrix, gray.shape[::-1], borderMode=cv.BORDER_REPLICATE)


def _retry_separator(gray, alignment):
    """A slight skew or a two-pixel shift can put the star beside the sampled center."""
    if not alignment or alignment[3] < .66:
        return None
    x, y, size, strength = alignment
    readings = []
    if strength >= .73:
        for dx in (-2, -1, 1, 2):
            mark = _aligned_separator(gray, x + dx * size, y, size, strength, refine=False)
            if mark:
                readings.append(mark)
    if len(readings) < 2:
        # A sleeve can leave the text angled even after correcting the card.
        for angle in (-3, 3):
            view = _tilted_footer(gray, x, y, angle)
            fitted = _footer_alignment(view)
            if fitted is None:
                continue
            cx, cy, r, score = fitted
            if score < .71 or abs(cx - x) > 5 or abs(cy - y) > 5:
                continue
            for dx in (0, -1, 1):
                mark = _aligned_separator(view, cx + dx * r, cy, r, score, refine=False)
                if mark:
                    readings.append(mark)
    if len(readings) >= 2 and len(set(readings)) == 1:
        return readings[0]
    return None


def camera_separator(image):
    """Locate the set/language separator in a native, upright camera view.

    Sleeves and loose framing move the footer. Find a row of set letters,
    a smaller isolated mark and two language letters on one baseline.
    Measure the mark relative to the letters, independent of the zoom.
    """
    h, w = image.shape[:2]
    if w < 160 or h < 225:
        return None
    gray = _footer_view(image)
    # A single matched footer also avoids eight component passes on
    # common low-resolution captures.
    alignment = _footer_alignment(gray)
    if alignment is None and w >= 260:
        # A perspective correction may leave just a sliver of border under
        # the set line. Extend the background for the alignment template only.
        padded = cv.copyMakeBorder(gray, 0, 7, 0, 0, cv.BORDER_REPLICATE)
        edge = _footer_alignment(padded)
        if (edge and edge[3] >= .66 and abs(edge[0] - 106) < 11
                and edge[1] + 8 * edge[2] < gray.shape[0] <= edge[1] + 12 * edge[2]):
            mark = _retry_separator(padded, edge)
            if mark:
                return mark
    if alignment is not None:
        mark = _aligned_separator(gray, *alignment)
        if mark is not None:
            return mark
        mark = _retry_separator(gray, alignment)
        if mark:
            return mark
    if w < 185 or h < 250:
        return None
    # Remove slowly varying glare from clear plastic without erasing the ink.
    bright = cv.subtract(gray, cv.GaussianBlur(gray, (0, 0), 6))
    readings = set()
    # At binder scale a point of the star can be smaller than a sensor
    # pixel. Look for a legible baseline over a wider range of contrast.
    small = w < 420
    levels = (36, 59, 24, 85, 17, 44, 71, 105) if small else (36, 59, 24, 85)
    for threshold in levels:
        _, labels, stats, centers = cv.connectedComponentsWithStats(np.uint8(bright > threshold))
        x, y, width, height, area = stats.T
        cx, cy = centers.T
        chars = np.flatnonzero((height >= 7) & (height <= 22) & (width >= 2) &
                               (width <= 22) & (area >= 13))
        marks = np.flatnonzero((cx > 65) & (cx < 260) & (height >= 3) & (height <= 17) &
                               (width >= 3) & (width <= 19) & (area >= 6) &
                               (width >= .7 * height) & (width <= 1.39 * height))
        if alignment is not None and alignment[3] >= .64:
            # A hidden separator must not move the search to rules text
            # or the artist credit when the footer itself is legible.
            mx, my, r, _ = alignment
            marks = marks[(np.abs(cx[marks] - mx) < 9 * r) & (np.abs(cy[marks] - my) < 6 * r)]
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
            # Outside the usual lower-left footer, two isolated strokes
            # from an artist credit can mimic the collector line. Require
            # three when the two-line template could not be registered.
            outside = cx[k] > 180 or cy[k] < 55
            if len(above) < (3 if outside and alignment is None else 2):
                continue
            if small:
                # Measure the ink relative to nearby letters. At low resolution
                # a defocused dot grows rounder but contains much less ink
                # than a star. Reject uncertain or overexposed marks.
                radius = round(size * .44)

                def ink(j):
                    px, py = round(cx[j]), round(cy[j])
                    return bright[py-radius:py+radius+1, px-radius:px+radius+1].sum()

                reference = np.median([ink(j) for j in letters])
                ratio = ink(k) / max(reference, 1)
                if .24 < ratio < .72 and max(width[k], height[k]) <= .74 * size:
                    readings.add("bullet")
                elif (1.12 < ratio < 2.85 and min(width[k], height[k]) >= .57 * size
                      and max(width[k], height[k]) <= 1.18 * size):
                    readings.add("star")
                if w < 260 or ratio < .8 or ratio > 1.12:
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
    if readings:
        return next(iter(readings)) if len(readings) == 1 else None
    # A diagonal reflection can brighten the set letters much more
    # than the language. Remove only the broad illumination gradient
    # and look for the same two lines near the bottom-left corner.
    base = cv.morphologyEx(gray, cv.MORPH_OPEN, np.ones((25, 25), np.uint8))
    clean = cv.subtract(gray, base)
    aligned = _footer_alignment(clean)
    if aligned is None:
        return None
    cx, cy, _, strength = aligned
    # A second alignment must agree with the first, or be strong and
    # in the expected position when the original footer was unreadable.
    if alignment is not None and alignment[3] >= .70:
        if strength < .71 or abs(cx - alignment[0]) > 5 or abs(cy - alignment[1]) > 5:
            return None
    elif strength < .72 or abs(cx - 106) > 14 or abs(cy - 232) > 24:
        return None
    return _aligned_separator(clean, *aligned)


def camera_finish(result, upright):
    """Read the physical copy after either visual matching or OCR."""
    if not result.get("candidates"):
        return
    mark = camera_separator(upright)
    if mark is None:
        return
    # The printed separator belongs to the camera image. Never copy a
    # treatment from the reference artwork, which may show another finish.
    def detected_finish(item):
        choices = item.get("finishes") or ()
        if mark == "star":
            return "etched" if "etched" in choices and "foil" not in choices else "foil"
        return "nonfoil"

    candidates = result["candidates"]
    choices = candidates[0].get("finishes") or ()
    detected = detected_finish(candidates[0])
    if choices and detected not in choices:
        # Only resolve a visual tie. A physical bullet can exclude a
        # foil-only variant of the same printing, for example.
        compatible = [card for card in candidates[1:]
                      if ("same_printed_number" in card.get("matches", ())
                          or (mark == "bullet" and "nonfoil_peer" in card.get("matches", ())))
                      and detected_finish(card) in card["finishes"]]
        if len(compatible) != 1:
            return
        card = compatible[0]
        candidates.remove(card)
        candidates.insert(0, card)
        choices = card["finishes"]
        detected = detected_finish(card)
    result["finish"] = dict(status="suggested", reason="camera_separator", separator=mark,
                            finish=detected, allowed=choices)
