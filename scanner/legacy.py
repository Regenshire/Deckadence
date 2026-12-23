"""Read older collector lines with copyright dates and fractions, without any artwork index."""
from collections import defaultdict
from dataclasses import dataclass
import json
from pathlib import Path
import re
from unicodedata import normalize


def load_sets(path):
    """Index the existing local set list. A set total alone cannot identify an expansion."""
    try:
        data = json.loads(Path(path).read_bytes())["data"]
        grouped = defaultdict(set)
        for row in data:
            if row.get("isOnlineOnly"):
                continue
            code = row.get("code")
            size = row.get("baseSetSize")
            date = row.get("releaseDate") or ""
            if (isinstance(code, str) and code and type(size) is int and size > 0
                    and re.fullmatch(r"\d{4}-\d{2}-\d{2}", date)):
                grouped[date[:4], size].add(code.upper())
        return {key: tuple(sorted(group)) for key, group in grouped.items()}
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return {}


@dataclass(frozen=True, slots=True)
class LegacyFooter:
    year: str
    number: str
    total: int
    codes: tuple[str, ...]
    lines: tuple[tuple[str, float], ...]
    confirmed: bool
    conflict: bool
    centered: bool


def _parse(text):
    compact = re.sub(r"\s+", "", normalize("NFKC", text).upper())
    # Require a copyright publisher fragment and a complete trailing fraction.
    # This excludes most artist signatures, flavor text and power/toughness.
    fraction = re.search(r"(?<!\d)(\d{1,4})/(\d{2,4})[.,]?$", compact)
    if not fraction or not 0 < int(fraction[1]) <= int(fraction[2]):
        return None
    head = compact[:fraction.start()]
    dates = list(re.finditer(r"199[89]|20\d{2}", head))
    if not dates:
        return None
    year = dates[-1]
    publisher = head[year.end():]
    if not ("WIZ" in publisher or "COAST" in publisher):
        return None
    return year[0], str(int(fraction[1])), int(fraction[2])


def _corroborates(text, selected, sets):
    """A missed slash can corroborate an explicit fraction, never create one."""
    compact = re.sub(r"\s+", "", normalize("NFKC", text).upper())
    tail = re.search(r"(?<![\d/])(\d{3,8})[.,]?$", compact)
    if not tail or "/" in compact:
        return False
    digits = tail[1]
    # Reject ambiguous splits even when one happens to match the first view.
    possibilities = set()
    for split in range(1, min(5, len(digits) - 1)):
        candidate = _parse(compact[:tail.start()] + digits[:split] + "/" + digits[split:])
        if candidate and (candidate[0], candidate[2]) in sets:
            possibilities.add(candidate)
    return possibilities == {selected}


def read_footer(image, reader, sets):
    """Cross-check a full copyright line and a narrower crop of the same text."""
    # Older centered credits sit above the modern lower-left copyright area.
    # Measure local print detail without imposing an image dependency on lookup.
    def contrast(strip):
        values = strip.astype("int16")
        return float(abs(values[:, 1:] - values[:, :-1]).mean())

    upper = contrast(image[871:882, 185:505])
    lower = contrast(image[888:899, 70:390])
    centered = upper > max(6., 1.5 * lower)
    regions = ([image[865:888, 139:534], image[866:887, 166:523]] if centered else
               [image[882:905, 44:466], image[882:905, 100:450]])
    lines = tuple(reader(regions))
    readings = [(_parse(text), score) for text, score in lines]
    supported = [(score, value) for value, score in readings
                 if value and score >= .72 and (value[0], value[2]) in sets]
    if not supported:
        return None
    _, selected = max(supported)
    year, number, total = selected
    conflict = any(value and value != selected for value, _ in readings)
    confirmed = not conflict and all(
        score >= .81 and (value == selected or (value is None and _corroborates(text, selected, sets)))
        for (text, score), (value, _) in zip(lines, readings)
    ) and len(lines) == 2
    return LegacyFooter(year, number, total, sets[year, total], lines, confirmed, conflict, centered)


_CREDIT = re.compile(r"^(?:[IHLST1]?L{1,2}US|ILLUS)[.,:®©@-]*")
_EARLY_YEAR = re.compile(r"(?<!\d)199[3-7](?!\d)")


def read_credits(image, reader):
    """Review hints for frames with an illustration credit and no printed number."""
    lines = reader([image[838:868, 42:514], image[852:896, 48:514], image[865:887, 44:512]])
    artists, years = set(), set()
    for text, score in lines:
        if score < .78:
            continue
        compact = re.sub(r"\s+", "", normalize("NFKC", text).upper())
        if "/" in compact or re.search(r"(?:199[89]|20\d{2})", compact):
            continue
        credit = _CREDIT.match(compact)
        dates = list(_EARLY_YEAR.finditer(compact))
        year = dates[-1] if dates else None
        if year and (credit or re.search(r"WIZ|WZARD|COAST", compact[year.end():])):
            years.add(year[0])
        if credit:
            value = compact[credit.end():]
            if year:
                value = value.removeprefix(year[0])
            name = "".join(c for c in normalize("NFKD", value.casefold()) if c.isalpha())
            if len(name) >= 6:
                artists.add(name)
    year = next(iter(years)) if len(years) == 1 else ""
    return year, tuple(sorted(artists)), [dict(text=t, score=s) for t, s in lines]
