"""Distinguish immediately usable text from a conditional back or prepared spell.

A gameplay row can combine keyword and role tags from both faces. Keep the
catalog and deck untouched. Project only the optional scorer's view of it.
"""
import re
from functools import lru_cache

_CONDITIONAL = frozenset(("transform", "prepare", "flip", "meld"))
# Remove a catalog role only when its action is on the other face and the
# front lacks it. Missing or unfamiliar wording must not clear unrelated tags.
_ROLES = {
    "Ramp": ("speed", r"\badd(?:s)? (?:\{|one|two|three|[a-z]+ mana)|\bless to cast\b|"
             r"\btreasure\b|additional land|land cards? [^.\n]*onto the battlefield|"
             r"search [^.\n]*(?:forest|island|swamp|plains|mountain)"),
    "Card draw": ("consistency",r"\bdraws? (?:a |an |that |[a-z]+ )?cards?\b|into your hand"),
    "Interaction": ("interaction",r"(?:destroy|exile|airbend|return|tap) (?:up to [a-z]+ )?(?:another )?target|"
                    r"counter target|damage to (?:any|target)|\bsacrifices? (?:a|an) (?:permanent|creature)"),
    "Board wipes": ("interaction",r"(?:destroy|exile|return|damage to) (?:each|all)|all creatures get -"),
    "Protection": ("resilience",r"hexproof|indestructible|protection from|phase[s]? out|can.t be countered"),
    "Recursion": ("resilience",r"(?:put|return|play|cast|exile) [^.\n]*\bfrom (?:a|your|all) graveyards?\b|"
                  r"flashback|unearth|escape|disturb|retrace|jump-start"),
    "Tokens": ("winCondition",r"\bcreate(?:s)? [^.\n]*\btoken"),
}
_PRESSURE = re.compile(r"\byou win the game\b|each opponent loses|damage to each opponent|"
                       r"extra turns?|additional combat phase|creatures you control (?:have|gain|get)|"
                       r"\bon each (?:other )?creature you control")
_ABILITY = re.compile(r"(?im)(?:^|, )(flying|trample|haste|double strike|menace|vigilance|"
                      r"flash|lifelink|deathtouch|reach|defender|first strike)(?=$|,| \()")


def _rules(face):
    return face.get("oracle_text") or face.get("text") or ""


def _unlock(layout, text):
    if layout == "prepare":
        line = next((line for line in text.splitlines() if "becomes prepared" in line.lower()), "")
        if line:
            return line.split(" (")[0].strip()
        return "The creature must be prepared before you can cast the spell copy."
    if re.search("cast from (?:a|your) graveyard",text,re.I):
        m = re.search(r"(?im)^flashback ((?:\{[^}]+\})+)",text)
        return "Cast from the graveyard" + (" for "+m[1]+" with flashback." if m else ".")
    m = re.search(r"(?im)^((?:\{[^}]+\})+)(, \{T\})?: [^\n.]*\btransform(?:ed)?\b",text)
    if m:
        return "Activate for "+m[1]+(" and tap the permanent." if m[2] else ".")
    m = re.search(r"(?i)at the beginning of combat on your turn, if you control ([^.,\n]+), you may transform",text)
    if m:
        return "At the start of combat on your turn, control "+m[1]+"."
    if re.search(r"(?im)^[iv]+ \u2014 [^\n]*\btransformed\b",text):
        return "Resolve the Saga chapter that transforms it."
    return "The front face must meet its printed condition."


@lru_cache(maxsize=2048)
def _separate(layout, first, second, other_type):
    front, back = first.lower(), second.lower()
    later = {k:axis for k,(axis,pattern) in _ROLES.items()
             if re.search(pattern,back) and not re.search(pattern,front)}
    axes = set()
    if "saga" in other_type.lower().split() or _PRESSURE.search(back):
        axes.add("winCondition")
    keywords = {v.lower() for v in _ABILITY.findall(first)}
    return tuple(later), tuple(sorted(axes)), tuple(sorted(keywords)), _unlock(layout,first)


def project(cards):
    """Return a per-slot list and setup notes keyed by the original Oracle ID."""
    views, notes = [], {}
    for card in cards:
        layout = card.get("layout")
        faces = card.get("faces_json") or ()
        if layout not in _CONDITIONAL or len(faces) < 2:
            views.append(card)
            continue
        first, second = faces[:2]
        if not (isinstance(first, dict) and isinstance(second, dict) and first.get("type_line") and second.get("type_line")):
            views.append(card)
            continue
        text = _rules(first)
        later, axes, printed, setup = _separate(layout,text,_rules(second),second["type_line"])
        tags = {k:v for k,v in (card.get("roleTags") or {}).items() if k not in later}
        keywords = [k for k in card.get("keywords") or () if k.lower() in printed
                    or (not _ABILITY.fullmatch(k) and k.lower() in text.lower())]
        views.append(dict(card, text=text, type_line=first["type_line"], power=first.get("power"),
                          toughness=first.get("toughness"), keywords=keywords, roleTags=tags))
        held = set(later).intersection(card.get("roleTags") or {})
        axes = set(axes).union(_ROLES[k][0] for k in held)
        if "Card draw" in held:
            axes.add("resilience")
        if axes:
            notes[card["oracleId"]] = dict(axes=sorted(axes), name=second.get("face_name") or "Other face",
                                            condition=setup, cost=second.get("mana_cost") if layout=="prepare" else "")
    return views, notes
