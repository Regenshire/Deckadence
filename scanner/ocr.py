"""Local line OCR for perspective-corrected cards. No downloads or catalogue access."""
from dataclasses import dataclass, replace
from pathlib import Path
import re

import cv2 as cv
import numpy as np
from PIL import Image

from .camera import HEIGHT, WIDTH
from .models import RECOGNITION, model_path
from .finish import finish_evidence
from .legacy import read_credits, read_footer as read_legacy_footer
from .valuation import lower_value_default, original_and_reprint
from .recognition import identify, parse_footer
from .retrieval import Reading, _code, _number, _title, _unpadded


class LineReader:
    """One warm recognizer per worker. Only load the line model packaged with RapidOCR."""

    def __init__(self, *, acceleration=True, threads=3):
        import onnxruntime as ort
        from rapidocr_onnxruntime.ch_ppocr_rec import TextRecognizer

        devices = ort.get_available_providers() if acceleration else []
        cuda = "CUDAExecutionProvider" in devices
        self._model = TextRecognizer(dict(
            model_path=str(model_path(RECOGNITION)),
            rec_img_shape=[3, 48, 320], rec_batch_num=6, intra_op_num_threads=threads,
            inter_op_num_threads=1, use_cuda=cuda, use_dml=not cuda and "DmlExecutionProvider" in devices,
        ))
        self.provider = self._model.session.session.get_providers()[0]

    def __call__(self, crops):
        results, _ = self._model(crops)
        return [(text.strip(), round(float(score), 4)) for text, score in results]


def warm_reader(*, acceleration=True):
    """Initialize on the OCR worker. Optional DirectML lives outside app packages."""
    import sys
    import logging

    local = Path(sys.prefix) / "scanner-dml"
    if acceleration and "onnxruntime" not in sys.modules and (local / "onnxruntime").is_dir():
        # Make the isolated provider available only for the initial runtime import.
        sys.path.insert(0, str(local))
        try:
            import onnxruntime
        except (ImportError, OSError):
            logging.getLogger(__name__).warning("Using the standard ONNX Runtime")
        finally:
            sys.path.remove(str(local))

    def start(enabled):
        engine = LineReader(acceleration=enabled)
        engine([np.zeros((h, w, 3), np.uint8) for h, w in ((46, 304), (19, 76), (18, 84))])
        return engine

    if acceleration:
        try:
            return start(True)
        except Exception:
            logging.getLogger(__name__).warning("Retrying scanner OCR on CPU", exc_info=True)
    return start(False)


def _title_region(image):
    return _trim_title(image[48:94, 48:604])


def _trim_title(line, *, threshold=125, gap=24):
    # The first large horizontal gap typically separates the name from mana costs.
    gray = cv.cvtColor(line, cv.COLOR_BGR2GRAY)
    edges = cv.Sobel(gray, cv.CV_16S, 1, 0)
    busy = np.where((np.abs(edges) > threshold).sum(axis=0) >= 3)[0]
    spaces = np.where((np.diff(busy) >= gap) & (busy[:-1] > 25))[0]
    end = int(busy[spaces[0]] + 9) if spaces.size else 503
    return line[:, :end]


def _early_title_retry(crop, reader, resolve):
    """One bounded batch for an unresolved title, solely for older-card review."""
    requests, rotations = [], []
    for rotation, image in ((0, crop), (180, crop[::-1, ::-1])):
        # Very early frames put the name higher than most modern cards.
        # Flat and covered title bars supply no usable text.
        line = image[33:81, 43:604]
        if cv.meanStdDev(cv.cvtColor(line, cv.COLOR_BGR2GRAY))[1][0, 0] < 6:
            continue
        requests.extend((_trim_title(line, threshold=85, gap=28),
                         _trim_title(image[40:88, 54:604], threshold=152, gap=29)))
        rotations.extend((rotation, rotation))
    if not requests:
        return None
    results = reader(requests)
    choices = {}
    for (text, score), rotation in zip(results, rotations):
        if score < .81 or not text:
            continue
        name = resolve(text)
        if not isinstance(name, str):
            continue
        # A gap inside the name can yield a different, shorter card title.
        compact = _title(name).replace(" ", "")
        if any(r == rotation and s >= .80 and _title(t).replace(" ", "").startswith(compact)
               and len(_title(t).replace(" ", "")) > len(compact)
               for (t, s), r in zip(results, rotations)):
            continue
        choices.setdefault((name, rotation), []).append((score, text))
    if len(choices) != 1:
        return None
    (name, rotation), support = next(iter(choices.items()))
    score, text = max(support)
    return name, rotation, dict(text=text, score=score, title_reads=len(support))


def _symbol_region(image):
    return Image.fromarray(cv.cvtColor(image[533:574, 554:620], cv.COLOR_BGR2RGB))


def _stamp_year(image, reader):
    """Positive evidence for a split two-line prerelease year. Require both halves."""
    top, bottom = reader([image[435:462, 61:116], image[462:496, 60:115]])
    if (top[0] == "20" and re.fullmatch(r"[0-9]{2}", bottom[0])
            and min(top[1], bottom[1]) >= .87):
        return top[0] + bottom[0]
    return ""


def _silver_stamp(image):
    """Positive-only test for a five-pronged silver mark near the lower right of the art.

    Match edges plus color and interior smoothness. A missing mark cannot rule
    out a promo, especially at an angle or with a reflective sleeve.
    """
    roi = image[390:505, 530:618]
    edges = cv.Canny(cv.cvtColor(roi, cv.COLOR_BGR2GRAY), 55, 130)
    distance = cv.distanceTransform(255 - edges, cv.DIST_L2, 3).clip(0, 8)
    affinity = np.exp(-.25 * distance**2)
    points = np.int32([[4, 41], [6, 13], [10, 36], [12, 36], [15, 8], [18, 36],
                       [21, 36], [25, 3], [28, 36], [31, 36], [34, 8], [37, 36],
                       [39, 36], [43, 13], [46, 41], [39, 45], [31, 53], [27, 62],
                       [25, 75], [22, 62], [17, 53], [11, 46]])
    outline = cv.polylines(np.zeros((78, 50), np.uint8), [points], True, 1, 1)
    filled = cv.fillPoly(np.zeros_like(outline), [points], 1)
    inside = cv.erode(filled, np.ones((3, 3), np.uint8)).astype(np.float32)
    _, saturation, value = cv.split(cv.cvtColor(roi, cv.COLOR_BGR2HSV))
    silver = (saturation < 42) & (value > 73) & (value < 225)
    shape = cv.matchTemplate(affinity, outline.astype(np.float32), cv.TM_CCORR) / outline.sum()
    color = cv.matchTemplate(silver.astype(np.float32), inside, cv.TM_CCORR) / inside.sum()
    clutter = cv.matchTemplate((edges > 0).astype(np.float32), inside, cv.TM_CCORR) / inside.sum()
    return bool((shape + .32 * color - .8 * clutter).max() >= 1.0)


def _border_color(image):
    """Review hint only. Require a uniform neutral margin on all four sides."""
    strips = (image[130:806:8, 9:17], image[130:806:8, -17:-9],
              image[9:17, 96:576:8], image[-17:-9, 96:576:8])
    limits = np.array([np.percentile(strip, [4, 96]) for strip in strips])
    if np.max(limits[:, 1]) < 68:
        return "black"
    if np.min(limits[:, 0]) > 163 and all(np.ptp(strip.mean(axis=(0, 1))) < 24 for strip in strips):
        return "white"
    return ""


def _legacy_mark_shape():
    # Five spikes and a tapering base. Use geometry only, no reference images.
    mask = np.zeros((37, 29), np.uint8)
    for x, y in ((5, 11), (9, 7), (14, 4), (19, 7), (23, 11)):
        cv.fillConvexPoly(mask, np.int32([(x, y), (x - 1, 18), (x + 1, 18)]), 255)
    cv.fillConvexPoly(mask, np.int32([(4, 18), (24, 18), (17, 24), (14, 33), (11, 24)]), 255)
    return cv.GaussianBlur(mask, (5, 5), 1.1)


_LEGACY_MARK = _legacy_mark_shape()


def _continuous_frame(image, border):
    """Require the same trim line above and through the expected stamp location."""
    gray = cv.cvtColor(image[840:896, 10:50], cv.COLOR_BGR2GRAY).astype(np.float32)
    bands = gray.reshape(8, 7, -1).mean(axis=1)
    # An occluder ending in this area can itself form a sharp vertical
    # edge. Check the border and its position against the upper reference.
    outside = bands[:, 4:14].mean(axis=1)
    if np.ptp(outside) > 5 or np.max(abs(outside - border)) > 5:
        return False
    lines = (bands[:, 19:28] + bands[:, 20:29]) * .5
    side = (bands[:, 14:23] + bands[:, 15:24] + bands[:, 16:25]) / 3
    rise = lines - side
    same = (np.abs(side - outside[:, None]).max(axis=0) <= 5)
    reference = np.median(rise[:3], axis=0)
    # A consistent positive ridge can be very faint on a black frame.
    # A flat patch, a seam starting mid-frame or a flash is insufficient.
    steady = (rise.min(axis=0) >= 4) & (np.median(rise, axis=0) >= 6)
    bounded = (rise.max(axis=0) <= reference * 3.2 + 6) & (rise.min(axis=0) >= reference * .17)
    # Texture can obscure a reference band above the stamp. Still
    # require a pronounced edge all the way through the stamp itself.
    texture = ((rise[:2].min(axis=0) >= 9) & (rise[4:].min(axis=0) >= 12) &
               (rise[4:].max(axis=0) <= rise[4:].min(axis=0) * 5))
    return bool(np.any(same & bounded & steady) or
                np.any(same & texture & (rise.max(axis=0) <= reference * 4 + 6)))


def legacy_list_mark(image):
    """Return a verified older List mark, an intact underlying frame, or unknown."""
    gray = cv.cvtColor(image[856:924, 8:66], cv.COLOR_BGR2GRAY)
    border = float(np.median(gray[:, :8]))
    if border > 70:
        return None
    _, score, _, (x, y) = cv.minMaxLoc(cv.matchTemplate(gray, _LEGACY_MARK, cv.TM_CCOEFF_NORMED))
    # A few reprint runs place the same glyph closer to the outside edge.
    # Only extend the horizontal search for a strong shape match.
    tolerance = 11 if score >= .90 else 8
    if score >= .84 and abs(8 + x + 14 - 35) <= tolerance and abs(856 + y + 18 - 891) <= 11:
        patch = gray[y:y+37, x:x+29]
        if (np.median(patch[16:20, 10:19]) - border >= 100 and
                np.median(patch[10:27, :3]) < border + 34 and
                (score >= .90 or np.percentile(patch[12:26, -3:], 90) < border + 50)):
            return True
    # A partial glyph at the correct position can be hidden behind a
    # straight sleeve edge. Do not interpret that edge as unmarked trim.
    near_mark = abs(8 + x + 14 - 35) <= 11 and abs(856 + y + 18 - 891) <= 11
    if score < (.55 if near_mark else .65) and _continuous_frame(image, border):
        # An occluding edge can hide most of the glyph and leave just
        # the right-hand spikes. A fragment only vetoes an absence check.
        fragment = _LEGACY_MARK[:, 19:]
        _, affinity, _, (fx, fy) = cv.minMaxLoc(cv.matchTemplate(gray, fragment, cv.TM_CCOEFF_NORMED))
        if (affinity >= .79 and 24 <= 8 + fx - 5 <= 46 and abs(856 + fy + 18 - 891) <= 11
                and gray[fy+10:fy+22, fx:fx+10].max() > border + 74):
            return None
        return False
    return None


def _list_mark(image):
    """Check the lower-left reprint mark only on a legible dark footer.

    A clipped, washed out, shifted or obstructed patch is unknown. A clearly
    empty patch is evidence only with dark surround and sharp print beside it.
    """
    patch = cv.cvtColor(image[871:913, 10:40], cv.COLOR_BGR2GRAY)
    neighbor = cv.cvtColor(image[873:908, 42:90], cv.COLOR_BGR2GRAY)
    dark = float(np.median(patch))
    if dark > 72 or np.percentile(neighbor, 94) - dark < 70:
        return None
    mask = (patch > dark + 72).astype(np.uint8)
    if not mask.any() and float(patch.max()) < dark + 32:
        return False
    count, _, stats, centers = cv.connectedComponentsWithStats(mask)
    if count < 2:
        return None
    largest = 1 + int(np.argmax(stats[1:, cv.CC_STAT_AREA]))
    _, _, w, h, area = stats[largest]
    cx, cy = centers[largest]
    if (11 <= w <= 26 and 15 <= h <= 35 and 75 <= area <= 360
            and abs(cx - 15) <= 6 and abs(cy - 20) <= 7 and area > .72 * mask.sum()):
        return True
    return None


def _footer_lines(number, code):
    # OCR frequently joins the rarity letter to a four-digit collector number.
    # Keep prefixes outside that specific printed pattern intact.
    number = re.sub(r"^([CURMLSPT])(\d{4}[A-Z]?)$", r"\1 \2", number.upper())
    code = re.sub(r"^([A-Z0-9]{2,5})[.*•·]([A-Z]{2,3})$", r"\1 · \2", code.upper())
    # The separator often disappears at lower resolutions. The language suffix
    # can still delimit a code, but cannot establish finish.
    code = re.sub(r"^([A-Z0-9]{3,5})[+·-]?(EN|DE|FR|IT|ES|PT|JA|KO|RU|JP)$", r"\1 \2", code)
    return number + "\n" + code


@dataclass(slots=True)
class _Pass:
    image: np.ndarray
    lines: list
    rotation: int

    @property
    def footer(self):
        return _footer_lines(self.lines[1][0], self.lines[2][0])

    def rank(self):
        fields = parse_footer(self.footer)
        return (bool(fields["set_code"]) + bool(fields["collector_number"]),
                sum(confidence for text, confidence in self.lines if text))


def _read(image, reader, rotation):
    lines = reader([_title_region(image), image[872:891, 40:116], image[890:908, 40:124]])
    return _Pass(image, lines, rotation)


def _resolve_spacing(index, name, footer, codes, *, legacy_codes=()):
    """Restore omitted word breaks only when the footer supports one spelling."""
    fields = parse_footer(footer)
    if not fields["collector_number"] or not (fields["set_code"] or codes or legacy_codes):
        return name
    lookup = Reading(set_code=fields["set_code"], collector_number=fields["collector_number"],
                     symbol_codes=codes, printed_footer=True, legacy_codes=legacy_codes)
    options = index.lookup(lookup, limit=20)
    if options["candidate_count"] > len(options["candidates"]):
        return name
    key = _title(name).replace(" ", "")
    alternatives = {title for row in options["candidates"] if not row["conflicts"]
                    for title in [*row["name"].split(" // "), *row.get("printed_names", ())]
                    if _title(title).replace(" ", "") == key}
    return alternatives.pop() if len(alternatives) == 1 else name


def _retry_set(attempt, reader, index, result):
    """Only revisit an unknown set when the other printed identifiers are clear."""
    footer = result["footer"]
    code = footer["set_code"]
    if (result.get("reason") != "conflicting_evidence" or len(code) not in (3, 4)
            or not footer["collector_number"] or footer["premium_marker"] is not None
            or min(attempt.lines[0][1], attempt.lines[1][1]) < .90 or index.has_set_code(code)):
        return None
    line = attempt.image[890:908, 40:124]
    gray = cv.cvtColor(line, cv.COLOR_BGR2GRAY)
    mono = cv.normalize(gray, None, 0, 255, cv.NORM_MINMAX)
    # The isolated code must agree with an independently cropped full line.
    # A substitution table alone cannot establish a printing.
    isolated, *lines = reader([line[:, :42], attempt.image[889:909, 38:127],
                               cv.cvtColor(mono, cv.COLOR_GRAY2BGR)])
    short = _code(isolated[0])
    close = ((len(code) == 3 and sum(a != b for a, b in zip(short, code)) == 1)
             or (len(code) == 4 and code.startswith(short)))
    if len(short) != 3 or not close or isolated[1] < .92 or not index.has_set_code(short):
        return None
    matches = []
    for text, confidence in lines:
        if confidence < .84:
            continue
        fields = parse_footer(_footer_lines("", text))
        candidate = fields["set_code"]
        if not candidate or not index.has_set_code(candidate):
            continue
        if candidate != short or fields["language"] != footer["language"]:
            return None
        matches.append((confidence, text))
    if not matches:
        return None
    confidence, raw = max(matches)
    return _Pass(attempt.image, [*attempt.lines[:2], (raw, confidence)], attempt.rotation), isolated


def _retry_number(attempt, reader, index, result):
    """Require two clean number reads before using an apparent OCR artifact."""
    (name, title_score), (raw, first_score), (_, code_score) = attempt.lines
    code = result["footer"]["set_code"]
    if (result.get("reason") not in ("partial_evidence", "conflicting_evidence", "uncertain_text")
            or title_score < .85 or first_score < .70 or code_score < .90 or not name
            or not code or not index.has_set_code(code) or index.has_collector(code, raw)):
        return None
    raw = _code(raw)
    plain = re.fullmatch(r"(\d{1,4})[.,]", raw)
    rarity = re.fullmatch(r"[CURMLSPT][.,]?([0-9OIL]{4})", raw)
    if plain:
        expected = plain[1]
    elif rarity and not re.fullmatch(r"[CURMLSPT]\d{4}", raw):
        expected = rarity[1].translate(str.maketrans("OIL", "011"))
    else:
        return None
    image = attempt.image
    if plain:
        gray = cv.cvtColor(image[872:891, 40:116], cv.COLOR_BGR2GRAY)
        second = cv.cvtColor(cv.normalize(gray, None, 0, 255, cv.NORM_MINMAX), cv.COLOR_GRAY2BGR)
    else:
        second = image[872:891, 57:110]
    reads = reader([image[871:892, 39:117], second])
    for text, score in reads:
        number = parse_footer(_footer_lines(text, ""))["collector_number"]
        if score < .90 or number != expected:
            return None
    return _Pass(image, [attempt.lines[0], reads[0], attempt.lines[2]], attempt.rotation), reads[1]


def _retry_title(attempt, reader, result):
    """Re-read just a near-miss title. Require a literal spelling in the second pass."""
    if result.get("reason") != "uncertain_text":
        return None
    fields = result["footer"]
    if not fields["set_code"] or not fields["collector_number"]:
        return None
    if min(attempt.lines[1][1], attempt.lines[2][1]) < .88:
        return None
    names = {name for row in result["candidates"]
             if not row["conflicts"] and row["uncertain"] == ["similar_name"]
             for name in [*row["name"].split(" // "), *row["printed_names"]]}
    if not names:
        return None
    line = _title_region(attempt.image)
    gray = cv.cvtColor(line, cv.COLOR_BGR2GRAY)
    gray = cv.normalize(gray, None, 0, 255, cv.NORM_MINMAX)
    sharp = cv.addWeighted(gray, 1.65, cv.GaussianBlur(gray, (0, 0), 1.5), -.65, 0)
    reads = reader([cv.cvtColor(sharp, cv.COLOR_GRAY2BGR), cv.resize(line, None, fx=1.35, fy=1)])
    hits = [(score, name, text) for text, score in reads if score >= .90 for name in names
            if _title(text).replace(" ", "") == _title(name).replace(" ", "")]
    if len({name for _, name, _ in hits}) != 1:
        return None
    return max(hits)


class CameraReader:
    """Resolve an upright or inverted normalized BGR card after it has been staged."""

    def __init__(self, index, symbols=None, reader=None, *, art=None, review_credits=True):
        self.review_credits = review_credits
        self.art = art
        self.index = index
        self.symbols = symbols
        self.lines = reader or warm_reader()

    def _legacy_result(self, attempt, footer, hits, codes):
        name, score = attempt.lines[0]
        title = _resolve_spacing(self.index, name, footer.number, codes, legacy_codes=footer.codes)
        reading = Reading(name=title, symbol_codes=codes, legacy_codes=footer.codes, printed_footer=True)
        result = identify(self.index, reading, footer=footer.number)
        result["footer"].update(copyright_year=footer.year, printed_total=footer.total,
                                possible_sets=footer.codes, copyright_position="center" if footer.centered else "left")
        evidence = {key: dict(text=text, score=value) for key, (text, value)
                    in zip(("title", "copyright", "copyright_check"), [attempt.lines[0], *footer.lines])}
        result.update(ocr=evidence, rotation=attempt.rotation, symbol_matches=hits)
        pair = original_and_reprint(result)
        if pair:
            # Even a weaker footer can have a clean mark that contradicts
            # the second view. Retain it as a veto, never as a promotion.
            result["list_mark"] = legacy_list_mark(attempt.image)
        if footer.conflict:
            result.update(status="review", reason="conflicting_readings")
        elif result["status"] == "matched" or pair:
            item = pair[0] if pair else result["candidates"][0]
            if not footer.confirmed or score < .90:
                result.update(status="review", reason="weak_ocr")
            elif (item["set_code"] not in footer.codes or not self.index.legacy_supported(item, footer.year)
                  or any(not self.index.has_set_code(code) for code in footer.codes)):
                result.update(status="review", reason="variant_evidence_required")
            elif pair:
                # The two records share the base printing's copyright line. Check
                # for a mark only after verifying that base, including hidden variants.
                mark = result["list_mark"]
                if mark is not None:
                    checked = identify(self.index, replace(reading, list_mark=mark), footer=footer.number)
                    for key in ("status", "reason", "candidates", "candidate_count"):
                        result[key] = checked[key]
                result["verified_legacy_pair"] = True
        result["finish"] = finish_evidence(result, attempt.image)
        return result

    def _review_early(self, result, crop):
        """An artist credit can rescue a shortlist, never an automatic choice."""
        if (result.get("reason") not in ("partial_evidence", "conflicting_evidence", "uncertain_text",
                                        "no_candidates") or result["symbol_codes"] or result.get("stamp_year")
                or result.get("silver_stamp") or result.get("list_mark") is not None
                or result["footer"].get("copyright_year") or result["footer"]["set_code"]
                or result["footer"].get("premium_marker") is not None):
            return
        # Preserve an actual number supported by the title. Short OCR fragments
        # of the artist line (including a copyright year) can look like numbers.
        numbers = {"number", "padded_number", "shared_printed_number"}
        if any("name" in row["matches"] and numbers.intersection(row["matches"])
               for row in result["candidates"]):
            return
        title = result["ocr"]["title"]
        rotation = result["rotation"]
        resolve = getattr(self.index, "early_title", None)
        if not resolve:
            return
        name = resolve(title["text"]) if title["score"] >= .81 else None
        if not name and "alternate_title" in result:
            if any("name" in item["matches"] for item in result["candidates"]):
                return
            title = result["alternate_title"]
            rotation = 180 - rotation
            name = resolve(title["text"])
        if not isinstance(name, str):
            if any("name" in item["matches"] for item in result["candidates"]):
                return
            recovered = _early_title_retry(crop, self.lines, resolve)
            if not recovered:
                return
            name, rotation, title = recovered
        upright = crop[::-1, ::-1] if rotation == 180 else crop
        year, artists, lines = read_credits(upright, self.lines)
        if not year and not artists:
            return
        border = _border_color(upright)
        reading = Reading(name=name, review_border=border, review_year=year, review_artists=artists)
        ordered = self.index.lookup(reading)
        matches = [set(row["matches"]) for row in ordered["candidates"]]
        # A lone reread must match an actual illustration credit. A year
        # shared by many cards is only useful alongside corroborated text.
        if title.get("title_reads") == 1 and not any("artist" in fields for fields in matches):
            return
        if not any("artist" in fields or "release_year" in fields for fields in matches):
            return
        # Keep contradictory OCR and the first shortlist inspectable. No hint
        # supplies the missing expansion or collector number for the matcher.
        result["credit_review"] = dict(title=title, rotation=rotation, year=year, lines=lines,
                                       initial_reason=result["reason"], initial_candidates=result["candidates"])
        result.update(status="review", reason="early_printing_review", border_hint=border or None,
                      candidates=ordered["candidates"], candidate_count=ordered["candidate_count"])

    def _finalize(self, result, crop):
        # Rank unnumbered copies only after both views have had a chance
        # to resolve the printing. Border color never selects a printing.
        if (result.get("reason") == "partial_evidence" and result["candidate_count"] > 1
                and not result["symbol_codes"] and not result["footer"].get("possible_sets")
                and not result["footer"]["set_code"] and not result["footer"]["collector_number"]
                and result["ocr"]["title"]["score"] >= .90 and "name" in result["candidates"][0]["matches"]):
            border = _border_color(crop)
            if border:
                hint = Reading(name=result["ocr"]["title"]["text"], review_border=border)
                ordered = self.index.lookup(hint)
                if ordered["candidate_count"] == result["candidate_count"]:
                    result.update(candidates=ordered["candidates"], border_hint=border)
        if self.review_credits:
            self._review_early(result, crop)
        # Only prewarmed fingerprints are consulted. A partial image cache never
        # eliminates an alternative, and shared artwork cannot identify a printing.
        if self.art is not None and result["candidates"]:
            rotation = result.get("credit_review", {}).get("rotation", result["rotation"])
            upright = crop[::-1, ::-1] if rotation == 180 else crop
            hints = self.art.compare(result, Image.fromarray(cv.cvtColor(upright, cv.COLOR_BGR2RGB)))
            if hints:
                result["art_support"] = hints
        if result.get("verified_legacy_pair") and result["status"] == "review":
            return lower_value_default(result, self.index.quotes)
        return result

    def identify(self, crop):
        return self._finalize(self._read_crop(crop), crop)

    def _read_crop(self, crop):
        if crop.shape != (HEIGHT, WIDTH, 3) or crop.dtype != np.uint8:
            raise ValueError("Expected a normalized BGR card crop")
        attempt = _read(crop, self.lines, 0)
        older = None
        attempts = ()
        if attempt.rank()[0] < 2:
            inverted = _read(cv.rotate(crop, cv.ROTATE_180), self.lines, 180)
            attempts = (attempt, inverted)
            attempt = max(attempts, key=lambda p: p.rank())
            sets = getattr(self.index, "legacy_sets", None)
            if isinstance(sets, dict) and sets and not any(parse_footer(p.footer)["set_code"] for p in attempts):
                # The older copyright line overlaps both modern OCR regions.
                # Require separate publisher, year and fraction evidence.
                for candidate in sorted(attempts, key=lambda p: p.lines[0][1], reverse=True):
                    if not candidate.lines[0][0] or candidate.lines[0][1] < .70:
                        continue
                    older = read_legacy_footer(candidate.image, self.lines, sets)
                    if older is not None:
                        attempt = candidate
                        break

        # Icon scores are provisional. Low-margin or weak similarities are neutral.
        hits = self.symbols.compare(_symbol_region(attempt.image)) if self.symbols else []
        codes = ()
        if (hits and hits[0]["similarity"] >= .90 and
                (len(hits) == 1 or hits[0]["similarity"] - hits[1]["similarity"] >= .045)):
            codes = hits[0]["codes"]

        if older is not None:
            return self._legacy_result(attempt, older, hits, codes)

        (name, name_score), (_, number_score), (_, code_score) = attempt.lines
        title = _resolve_spacing(self.index, name, attempt.footer, codes)
        result = identify(self.index, Reading(name=title, symbol_codes=codes, printed_footer=True), footer=attempt.footer)
        set_retry = _retry_set(attempt, self.lines, self.index, result)
        number_retry = _retry_number(attempt, self.lines, self.index, result) if not set_retry else None
        initial_set, initial_number = attempt.lines[2], attempt.lines[1]
        if set_retry or number_retry:
            revised, isolated = set_retry or number_retry
            spelling = _resolve_spacing(self.index, name, revised.footer, codes)
            checked = identify(self.index, Reading(name=spelling, symbol_codes=codes, printed_footer=True),
                               footer=revised.footer)
            if any("name" in row["matches"] and not row["conflicts"] and not row["uncertain"]
                   for row in checked["candidates"]):
                title, attempt, result = spelling, revised, checked
                code_score, number_score = attempt.lines[2][1], attempt.lines[1][1]
            else:
                set_retry = number_retry = None
        retry = _retry_title(attempt, self.lines, result) if not (set_retry or number_retry) else None
        if retry:
            name_score, title, raw = retry
            # Re-run the complete lookup, including alternatives outside the original shortlist.
            result = identify(self.index, Reading(name=title, symbol_codes=codes, printed_footer=True),
                              footer=attempt.footer)
        list_mark = None
        if (result["status"] == "review" and
                any(row["set_code"] == "PLST" for row in result["candidates"])):
            list_mark = _list_mark(attempt.image)
            if list_mark is not None:
                reading = Reading(name=title, symbol_codes=codes, list_mark=list_mark, printed_footer=True)
                result = identify(self.index, reading, footer=attempt.footer)
        stamp, year = False, ""
        if result.get("reason") == "variant_evidence_required" and list_mark is not True:
            stamp = _silver_stamp(attempt.image)
            if not stamp:
                year = _stamp_year(attempt.image, self.lines)
            if stamp or year:
                reading = Reading(name=title, symbol_codes=codes, list_mark=list_mark,
                                  printed_footer=True, silver_stamp=stamp, stamp_year=year)
                result = identify(self.index, reading, footer=attempt.footer)
        result["list_mark"] = list_mark
        result["silver_stamp"] = stamp
        result["stamp_year"] = year
        evidence = {key: {"text": text, "score": score} for key, (text, score) in
                    zip(("title", "number", "set_line"), attempt.lines)}
        if set_retry:
            result["initial_set_line"] = dict(text=initial_set[0], score=initial_set[1])
            result["isolated_set_code"] = dict(text=isolated[0], score=isolated[1])
        if number_retry:
            result["initial_number"] = dict(text=initial_number[0], score=initial_number[1])
            result["number_check"] = dict(text=isolated[0], score=isolated[1])
        if retry:
            result["initial_title"] = evidence["title"]
            evidence["title"] = {"text": raw, "score": name_score}
        result.update(ocr=evidence, rotation=attempt.rotation, symbol_matches=hits)
        if self.review_credits and result["status"] != "matched" and not result["footer"]["set_code"]:
            for candidate in attempts:
                text, score = candidate.lines[0]
                if candidate.rotation != attempt.rotation and text and score >= .85:
                    result["alternate_title"] = dict(text=text, score=score)
        if result["status"] == "matched":
            if (name_score < .80 or number_score < .86 or
                    (result["footer"]["set_code"] and code_score < .84)):
                result.update(status="review", reason="weak_ocr")
        result["finish"] = finish_evidence(result, attempt.image)
        return result

    def _legacy_views(self, primary, crop, alternate):
        """Exhaust a second view before assigning any value-based default."""
        if primary["list_mark"] is not None:
            upright = alternate[::-1, ::-1] if primary["rotation"] == 180 else alternate
            other_mark = legacy_list_mark(upright)
            primary["second_list_mark"] = other_mark
            if other_mark is None or other_mark == primary["list_mark"]:
                return primary
        else:
            other = self._read_crop(alternate)
            primary["second_read"] = other["reason"]
            # Both views must describe the same physical printing family. A weak,
            # conflicting or unrelated second reading must not trigger a default.
            if (other.get("verified_legacy_pair") and primary["rotation"] == other["rotation"]
                    and primary["footer"] == other["footer"]
                    and {r["card_uuid"] for r in primary["candidates"]} ==
                        {r["card_uuid"] for r in other["candidates"]}):
                if other["status"] == "matched":
                    return dict(other, recovered_from=primary["reason"])
                return primary
            if not other.get("verified_legacy_pair") and other["reason"] in (
                    "weak_ocr", "no_candidates", "partial_evidence", "uncertain_text"):
                return dict(primary, reason="inconclusive_second_view")
        primary.update(status="review", reason="conflicting_readings")
        primary["finish"] = finish_evidence(primary, crop)
        return primary

    def identify_pair(self, crop, alternate):
        """Try a second view of the same presentation when the primary read is weak."""
        primary = self._read_crop(crop)
        if primary.get("verified_legacy_pair"):
            result = self._legacy_views(primary, crop, alternate)
        else:
            result = self._retry_view(primary, crop, alternate)
        return self._finalize(result, alternate if "recovered_from" in result else crop)

    def _retry_view(self, primary, crop, alternate):
        if primary["status"] == "matched":
            # The tracker guarantees a stable orientation within this presentation.
            if primary["rotation"] == 180:
                crop, alternate = crop[::-1, ::-1], alternate[::-1, ::-1]
            primary["finish"] = finish_evidence(primary, crop, alternate)
            return primary
        if primary["reason"] in ("ambiguous_printing", "variant_evidence_required", "conflicting_readings"):
            return primary
        other = self._read_crop(alternate)
        primary["second_read"] = other["reason"]
        if other["status"] != "matched":
            return primary
        # Another crop is allowed to clarify missing evidence, never to silently
        # replace a plausible printing with contradictory fields.
        selected = other["candidates"][0]["card_uuid"]
        plausible = {item["card_uuid"] for item in primary["candidates"] if not item["conflicts"]}
        if plausible and selected not in plausible:
            return primary
        if primary["reason"] == "conflicting_evidence":
            return primary
        for key, normalize_value in (("set_code", _code), ("collector_number", _number),
                                     ("language", _code), ("premium_marker", bool),
                                     ("copyright_year", _code), ("printed_total", int)):
            first = primary["footer"].get(key)
            second = other["footer"].get(key)
            if first is None or first == "":
                continue
            if key == "collector_number":
                agrees = _unpadded(_number(first)) == _unpadded(_number(second))
            else:
                agrees = normalize_value(first) == normalize_value(second)
            if second is None or second == "" or not agrees:
                return primary
        if primary["ocr"]["title"]["score"] >= .88:
            a = _title(primary["ocr"]["title"]["text"]).replace(" ", "")
            b = _title(other["ocr"]["title"]["text"]).replace(" ", "")
            if a and a != b:
                return primary
        if primary.get("list_mark") is not None and primary["list_mark"] != other.get("list_mark"):
            return primary
        if primary.get("stamp_year") and primary["stamp_year"] != other.get("stamp_year"):
            return primary
        if primary.get("silver_stamp") and not other.get("silver_stamp"):
            return primary
        if primary["rotation"] == other["rotation"]:
            if other["rotation"] == 180:
                crop, alternate = crop[::-1, ::-1], alternate[::-1, ::-1]
            other["finish"] = finish_evidence(other, alternate, crop)
        other["recovered_from"] = primary["reason"]
        return other
