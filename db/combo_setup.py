"""Spellbook setup separate from the number of named ingredients.

A spell cast is an event. Prior casts need not be distinct physical cards.
Only recognize a pair when the setup is explained by its pieces or normal
mana and timing. Keep other matches inspectable, with the source wording.
"""
import re

from . import combo_states

_WORDS = {w:i for i,w in enumerate("zero one two three four five six seven eight nine ten eleven twelve".split())}
_WORDS.update(a=1, an=1)
_NUMBER = r"\d+|" + "|".join(_WORDS)
_BEFORE = re.compile(
    r"\b(?:(?:you(?:'ve| (?:must |already )?have)?|(?:a |each )?player has) (?:already |previously )?cast "
    r"(?P<least>at least |a minimum of |exactly )?(?P<n>" + _NUMBER + r")\s+(?:other |additional )?"
    r"(?:[\w/-]+ ){0,5}?(?:spells?|instants? and/or sorceries|instants?|sorceries)\b"
    r"|(?P<minimum>at least )?(?P<passive>" + _NUMBER + r") (?:other )?(?:\w+ ){0,3}spells? (?:have |has |must have |were |was )"
    r"(?:already |previously )?(?:been )?cast\b)")
_STORM = re.compile(r"\bstorm count (?:is |of |must be )?(?:at least |equal to or greater than )?("+_NUMBER+r")\b")
_CAST = re.compile(r"\b(?:cast(?:able|ing)?|storm count|spells? (?:on (?:the )?stack|in (?:your )?hand)|"
                   r"(?:instant|sorcery|instant or sorcery)(?: card)? in (?:your )?hand)\b")
# Always match a complete clause. An additional requirement on the same
# line must not disappear when the first part just specifies a mana cost.
_ORDINARY = re.compile(
    r"(?:untapped|tapped|without summoning sickness|is level \d+|is prepared|"
    r"(?:#|the room) (?:is (?:unlocked|untapped|tapped)|(?:does not|doesn't) have summoning sickness|didn't enter this turn)|"
    r"you (?:are able to cast|have enough mana (?:available )?to (?:re)?cast) #|"
    r"you (?:have not|haven't) cast (?:an? |any )?(?:[a-z]+ ){0,5}spells? this turn|"
    r"(?:it is |it must be )?your (?:turn|(?:first |second |precombat |postcombat )?main phase)|"
    r"you (?:have not|haven't) activated #'s exhaust ability|"
    r"you (?:have no|do not have any) instants? (?:and/or|or) sorceries in your graveyard|"
    r"your library (?:isn't|is not) empty|(?:\{[0-9wubrgc/]+\})+|"
    r"your life total is at least \d+|you have at least \d+ life)")
_OTHER = re.compile(r"\b(?:you control|you have a way to|in (?:your )?hand|hand size|"
                    r"(?:other|another|additional) (?:\w+ ){0,3}(?:cards?|permanents?|creatures?|artifacts?))\b")


def _count(token):
    return int(token) if token.isdecimal() and len(token) < 5 else _WORDS.get(token, 0)


def requirement(record, cards=None):
    pieces = record.get("pieces", ())
    lines = [*record.get("prerequisites", ()), *(s for p in pieces for s in p.get("states", ()))]
    if not lines and not record.get("mana"):
        return None
    normalized = combo_states.normalize
    text = normalized(" ".join(lines))
    match = _BEFORE.search(text)
    if match and (n := _count(match["n"] or match["passive"])):
        when = " this turn" if "this turn" in text else ""
        modifier = "exactly " if match["least"] == "exactly " else "at least " if match["minimum"] or match["least"] else ""
        label = f"Requires {modifier}{n} earlier " + ("cast" if n == 1 else "casts") + when
        return dict(kind="priorCasts", count=n, label=label)
    storm = _STORM.search(text)
    if storm and (n := _count(storm[1])):
        return dict(kind="storm", count=n, label=f"Requires a storm count of at least {n}")
    if re.search(r"\byou have an additional castable (?:instant|sorcery)\b", text):
        kind = "instant" if "additional castable instant" in text else "sorcery"
        return dict(kind="spell", label=f"Requires another {kind} you can cast")
    if record.get("extraSpell"):
        return None  # A separate in-hand spell has its own candidate list.
    if re.search(r"\b(?:additional|another|other) (?:[a-z/]+ ){0,4}(?:spell|instant|sorcery)\b",
                 normalized(record.get("mana") or "")):
        return dict(kind="spell", label="Requires another spell")
    if not lines or len(pieces) != 2 or record.get("requires"):
        return None
    unknown = [part for part in combo_states.clauses(pieces, record.get("prerequisites", ()), cards or {})
               if not _ORDINARY.fullmatch(part)]
    if not unknown:
        return None
    if any(re.search(r"\b(?:opponents?|another player)\b", p, re.I) for p in record.get("prerequisites", ())):
        return None  # pair_type keeps opponent-dependent setups separate.
    if any(re.search(r"(?:more cards? in (?:your )?hand than|cards? in (?:your )?hand (?:that is )?(?:above|greater than)) your maximum hand size", p)
           for p in unknown):
        return dict(kind="resource", label="Requires more cards than your hand limit")
    if any(_CAST.search(p) for p in unknown):
        return dict(kind="spell", label="Requires spell setup")
    if any(_OTHER.search(p) for p in unknown):
        return dict(kind="resource", label="Requires additional resources")
    return dict(kind="unknown", label="Additional setup required")
