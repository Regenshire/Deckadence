"""Map OCR regions and an optional isolated camera symbol to printing evidence.

This boundary accepts recognized strings. No dependencies on a camera, OCR engine,
cached artwork, or a particular UI. Keep the raw readings in the capture session.
"""
from dataclasses import replace
import re
from unicodedata import normalize

from .retrieval import Reading, _number, _unpadded, _code


# Restrict parsing to the collector and set/language lines. Artist names, years
# and text in the rules box can otherwise masquerade as numbers or set codes.
_SET_LINE = re.compile(
    r"^([A-Z0-9]{2,6})\s*([•·★]|\s+)\s*(EN|DE|FR|IT|ES|PT|JA|JP|KO|RU|ZHS|ZHT|CS|CT|PH|HE|LA|GRC|AR)\b"
)
_NUM = r"([A-Z]?-?[0-9OIL]{1,5}[A-Z★]?(?:\s*/\s*\d{1,5})?)"
_COLLECTOR = re.compile(r"^(?:[CURMLSPT]\s+|#\s*)?" + _NUM + r"(?:\s+[CURMLSPT])?$")


# Modern promos put P in the rarity slot. A short event label may follow
# the four digits. A literal collector suffix (115p) stays part of the number.
_PROMO_LINE = re.compile(r"^P\s*(\d{4})(?:\s+[A-Z][A-Z '\-]+)?$")


def parse_footer(text):
    """Extract unambiguous printed fields from a cropped footer OCR result."""
    sets, languages, numbers, markers = set(), set(), set(), set()
    promo_numbers = set()
    for line in normalize("NFKC", text or "").upper().splitlines():
        line = line.strip()
        if not line:
            continue
        match = _SET_LINE.match(line)
        if match:
            code, mark, language = match.groups()
            sets.add(code)
            languages.add(language)
            if mark in ("★", "•"):
                markers.add(mark)
            continue
        promo = _PROMO_LINE.fullmatch(line)
        if promo:
            promo_numbers.add(promo[1])
            numbers.add(promo[1])
            continue
        match = _COLLECTOR.fullmatch(line)
        if match and any(ch.isdigit() for ch in match[1]):
            numbers.add(match[1].replace(" ", ""))
    return {
        "set_code": next(iter(sets)) if len(sets) == 1 else "",
        "collector_number": next(iter(numbers)) if len(numbers) == 1 else "",
        "language": next(iter(languages)) if len(languages) == 1 else "",
        "promo_indicator": bool(promo_numbers) and len(numbers) == 1,
        "premium_marker": markers == {"★"} if len(markers) == 1 else None,
        "conflicting_fields": [key for key, values in (
            ("set_code", sets), ("collector_number", numbers),
            ("language", languages), ("premium_marker", markers)) if len(values) > 1],
    }


def identify(index, reading: Reading, *, footer="", symbol_index=None, symbol_crop=None, limit=5):
    """Combine primary evidence. Never count copies or assume an unknown finish."""
    fields = parse_footer(footer)
    conflicts = list(fields["conflicting_fields"])
    if fields["promo_indicator"]:
        reading = replace(reading, promo_indicator=True)
    for key, canonical in (("collector_number", lambda x: _unpadded(_number(x))), ("set_code", _code)):
        value = getattr(reading, key)
        if fields[key] and canonical(value) and canonical(value) != canonical(fields[key]):
            conflicts.append(key)
        elif fields[key]:
            reading = replace(reading, **{key: fields[key]})
    if symbol_index is not None and symbol_crop is not None:
        icons = symbol_index.suggest(symbol_crop)
        if icons:
            prior = {_code(sc) for sc in reading.symbol_codes}
            if prior and prior.isdisjoint(icons):
                conflicts.append("symbol")
            reading = replace(reading, symbol_codes=tuple(sorted(prior.union(icons))))

    result = index.lookup(reading, limit=limit)
    result.update(footer=fields, symbol_codes=reading.symbol_codes)
    if conflicts:
        result.update(status="review", reason="conflicting_readings", conflicting_fields=conflicts)
    return result
