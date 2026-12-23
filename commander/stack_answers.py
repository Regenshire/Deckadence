"""Resolve stack interaction on the face that actually answers the spell."""
from dataclasses import dataclass
from functools import lru_cache
import re


@dataclass(frozen=True)
class Response:
    method: str
    face: int
    # Only actions castable directly from hand can be held in reserve.
    ready: bool
    cost: float | None
    label: str
    abilities: bool = False
    broad: bool = False


@lru_cache(maxsize=4096)
def _classify(text, instant):
    # Ignore printed reminder text. Ward protects the object being targeted
    # and never lets the player choose an unrelated spell to counter.
    if not any(word in text for word in ("spell", "ability", "abilities", "end the turn")):
        return None
    text = re.sub(r"\([^()]*\)", "", text)
    counters = re.findall(r"\bcounter ((?:up to |any number of )?(?:(?:one|two|three|four|x|another) )?(?:target|each|all)\b[^.\n]*)", text)
    # Ignore objects named in conditions ("ability of a spell", "unless
    # its controller ..."). A spell or ability must itself be a target.
    targets = [re.split(r" (?:unless|if|of|that|with|from|controlled by) ", s)[0] for s in counters]
    spells = [s for s, obj in zip(counters, targets) if re.search(r"\bspells?\b", obj)]
    abilities = any(re.search(r"\babilit(?:y|ies)\b", s) for s in targets)
    if spells:
        broad = any(re.match(r"target spell(?:$|,| and (?:you|its controller)\b)", s.strip()) for s in spells)
        if "if the gift was promised" in text and "instead counter target spell" in text:
            label, broad = "Any spell only with a promised gift", False
        elif re.search(r"\bunless\b", " ".join(spells)):
            label, broad = "Can be stopped by paying a cost", False
        elif broad:
            label = "Can counter any spell"
        elif any(s.startswith("all ") for s in spells):
            label = "Counters multiple spells"
        else:
            label = "Limited spell targets"
        return ("counter", label, abilities, broad)
    if abilities:
        return ("ability", "Counters abilities only", True, False)
    if (re.search(r"\breturn target (?:[\w-]+ ){0,5}spell\b[^.\n]*to (?:its|their) owner.s hand", text)
            or re.search(r"\b(?:copy )?target [^.\n]*\bspell\b[^.\n]*return (?:it|that spell) to its owner", text)):
        return ("return", "Returns the spell to hand", False, False)
    if re.search(r"\bexile (?:target (?:\w+ )*spell|all (?:other )?spells|any number of target spells)\b", text):
        return ("exile", "Exiles spells on the stack", False, False)
    if re.search(r"\btarget spell\b[^.\n]*(?:top|bottom)[^.\n]*library", text):
        return ("library", "Moves a spell to the library", False, False)
    if instant and re.search(r"(?:^|\n|[.]\s+)end the turn\.", text):
        return ("turn", "Ends the turn and clears the stack", False, False)
    if re.search(r"\b(?:change the targets? of|choose new targets? for) target (?:[\w-]+ ){0,4}spell\b", text):
        return ("redirect", "Changes a spell's target", False, False)
    return None


def response(card):
    """Use a castable face, excluding transform backs, and count a physical card once."""
    faces = card.get("faces_json") or [card]
    if card.get("layout") not in ("split", "adventure", "modal_dfc"):
        faces = faces[:1]
    results = []
    for index, face in enumerate(faces):
        text = (face.get("oracle_text") or face.get("text") or "").lower()
        instant = "Instant" in (face.get("type_line") or "").split()
        found = _classify(text, instant)
        if not found:
            continue
        method, label, abilities, broad = found
        flash = bool(re.search(r"(?:^|\n|, )flash(?:$|\n|,| \()", text))
        ready = instant or (flash and bool(re.search(r"when [^.\n]+ enters\b", text)))
        if not ready:
            label += " · Requires setup"
        mv = face.get("mana_value")
        if not face.get("mana_cost") or "{X}" in face["mana_cost"] or (mv is not None and mv < 0):
            mv = None
        results.append(Response(method, index, ready, mv, label, abilities, broad))
    return min(results, key=lambda r: (not r.ready, r.cost if r.cost is not None else 99), default=None)

