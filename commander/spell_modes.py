"""Minimum payments for spells that require at least one paid Spree mode.

Printed mana value still governs card eligibility. Return a separate payment
per named choice so the cheapest spell cannot stand in for a different effect.
"""
from functools import lru_cache
import re
from typing import NamedTuple


class Choice(NamedTuple):
    code: str
    value: int
    extra: str
    effect: str


_FIXED = re.compile(r"(?:\{(?:\d{1,2}|[WUBRGC](?:/[WUBRGC])?)\})+",re.I)
_LINE = re.compile(r"^\+\s*((?:\{[^{}]+\})+)\s*(?:—|–|-)\s*(.+)$")


@lru_cache(maxsize=512)
def _choices(base,text):
    if not _FIXED.fullmatch(base):
        return ()
    result = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line.startswith("+"):
            continue
        match = _LINE.fullmatch(line)
        if not match or not _FIXED.fullmatch(match[1]):
            # An unknown option could be cheaper. Never use a bare base cost.
            return ()
        extra = match[1].upper()
        symbols = re.findall(r"\{([^}]+)\}",base.upper()+extra)
        generic = sum(int(s) for s in symbols if s.isdecimal())
        pips = [s for s in symbols if not s.isdecimal()]
        code = ("{"+str(generic)+"}" if generic or not pips else "")+"".join("{"+p+"}" for p in pips)
        result.append(Choice(code,generic+len(pips),extra,match[2]))
    return tuple(result)


def spree(card):
    """None for ordinary spells, empty tuple for an unpriced mandatory choice."""
    face = (card.get("faces_json") or [card])[0]
    text = face.get("oracle_text") or face.get("text") or ""
    if not re.search(r"(?im)^spree(?:$|[ (])",text):
        return None
    return _choices(face.get("mana_cost") or "",text)


def minimum(card):
    choices = spree(card)
    if choices is None:
        return card.get("mana_value")
    return min((m.value for m in choices),default=None)
