"""Deck fit for battlefield recovery. Returning a permanent is not casting it."""
from dataclasses import dataclass
from functools import lru_cache
from math import ceil, comb
import re

from .conditional_support import exchanges_artifacts

TYPES = r"creature|artifact|enchantment|permanent|planeswalker|aura|equipment"
CLAUSE = re.compile(
    r"\b(?:return|put) (?:up to (?:one|two) )?(?:a |an |one |all |two )?(?:target )?"
    r"(?:(?P<qualifier>nonlegendary|legendary) )?(?P<types>(?:nonland )?(?:"+TYPES+r")(?: (?:or|and) (?:"+TYPES+r"))?) cards?"
    r"(?: with (?P<stat>mana value|power) (?P<limit>\d+) or less)? from (?P<where>your|a|all|their) graveyards? "
    r"(?:to|onto) the battlefield\b")
MASS = re.compile(r"each player exiles all (?P<types>creature|artifact) cards from their graveyard, "
                  r"then sacrifices all (?:creatures|artifacts) they control, then puts all cards "
                  r"they exiled this way onto the battlefield")

@dataclass(frozen=True)
class Recovery:
    kinds: tuple
    limit: int | None
    scope: str
    multi: bool
    delay: int | None
    timing: str
    qualifier: str | None
    power: int | None

    def matches(self, target):
        front = target if target.get("layout") == "split" else _front(target)
        line = set((front.get("type_line") or "").lower().split())
        if self.qualifier and ("legendary" in line) != (self.qualifier == "legendary"):
            return False
        if self.power is not None:
            value = str(front.get("power"))
            if not value.lstrip("-").isdecimal() or value.count("-") > 1 or int(value) > self.power:
                return False
        if target["role"] != "main" or "land" in line:
            return False
        if self.limit is not None and (front.get("mana_value") is None or front["mana_value"] > self.limit):
            return False
        if "permanent" in self.kinds and line & {"creature","artifact","enchantment","planeswalker","battle"}:
            return True
        return bool(line.intersection(self.kinds))


@lru_cache(maxsize=8192)
def detect(text, tags, *, require_tag=True):
    if exchanges_artifacts(text) or {"reanimate-cast","reanimate-from-opponent","reanimate-face-down"} & tags:
        return None
    if "sacrifice an artifact" in text or "sacrifice a creature" in text:
        return None
    qualifier = power = None
    match = CLAUSE.search(text)
    if match:
        limit = int(match["limit"]) if match["limit"] else None
        qualifier = match["qualifier"]
        if match["stat"] == "power":
            power, limit = limit, None
        where = match["where"]
        if where == "their":
            return None
        multi = "all " in match[0] or "mass-reanimation" in tags
    else:
        match = MASS.search(text)
        if not match:
            return None
        where, limit, multi = "each player", None, True
    kinds = tuple(re.findall(TYPES,match["types"]))
    if require_tag and not any("reanimate-"+k in tags for k in kinds):
        return None
    if re.search(r"(?:opponent|that player|target player|they) (?:may )?$", text[:match.start()]):
        return None
    if re.search(r"^[^.\n]*under (?:their|an opponent.s|that player.s) control", text[match.end():]):
        return None
    if where == "all" and "under their owners" in text:
        where = "each player"
    delay, timing = _timing(text[:match.start()])
    return Recovery(kinds, limit, where, multi, delay, timing, qualifier, power)


def _timing(prefix):
    # Only cost a route whose timing is explicit. Leave conditional abilities
    # visible without promising access at the permanent's casting cost.
    line = prefix.rsplit("\n", 1)[-1]
    chapter = re.match(r"^(i|ii|iii|iv|v)(?:, [iv]+)* \u2014 ", line)
    if chapter:
        return ("i","ii","iii","iv","v").index(chapter[1]), "Chapter " + chapter[1].upper()
    if "level " in prefix or ":" in line or re.search(r"\{[^}]+\}[^.\n]*: choose", prefix):
        return None, "Requires a separate activation or level"
    if "at the beginning of your upkeep" in line:
        return 1, "Next upkeep"
    if "at the beginning of your end step" in line:
        return 0, "Your end step"
    if re.search(r"\bwhen(?:ever)? (?:this (?:creature|enchantment|artifact)|[^\n,.]+) enters(?: or attacks)?,", line):
        return 0, "On entry"
    if "when you unlock this door" in line:
        return 0, "When unlocked"
    if "when you cast this spell" in line:
        return 0, "On cast"
    if re.search(r"\b(?:if|whenever|when|unless|until|at the beginning)\b", line):
        return None, "Requires a separate condition"
    return 0, "On resolution"


def _front(card):
    return (card.get("faces_json") or [card])[0]


def castable_faces(card):
    if card.get("layout") in ("split", "modal_dfc", "adventure") and card.get("faces_json"):
        return card["faces_json"]
    return (_front(card),)


def _text(card):
    face = _front(card)
    return (face.get("oracle_text") or face.get("text") or "").lower()


def _cost(card):
    face = _front(card)
    mv = face.get("mana_value")
    mana = face.get("mana_cost") or ""
    if mv is not None and mv >= 0 and mana and "{X}" not in mana:
        return ceil(mv)


def _discard(card):
    """Unrestricted, chosen discard on the turn this card is cast."""
    cost = _cost(card)
    if cost is None or cost > 6:
        return None
    text = _text(card)
    line = _front(card).get("type_line") or ""
    if re.search(r"(?m)^\+\d+: discard up to (?:two|three) cards", text) and "Planeswalker" in line:
        return cost
    if re.search(r"(?m)^when [^.,\n]+ enters, (?:you may )?discard (?:any number of cards|a card|two cards)", text):
        return cost
    if not ({"Instant","Sorcery"} & set(line.split())):
        return None
    if re.search(r"^(?:as an additional cost to cast this spell, |draw (?:a card|two cards|three cards),? then )"
                 r"discard (?:a card|two cards)\.", text):
        return cost
    return None


@lru_cache(maxsize=4096)
def _odds(size, lands, cost, turn, targets, outlets=(), leader=None):
    """Source already in the opening hand. Remaining pool excludes the source.

    First measure having a compatible card and sufficient land mana. Then
    require a separate, affordable discard outlet and the card one turn
    earlier. An outlet can itself be a compatible target, never both at once.
    """
    draws = 6 + turn
    if cost > turn or size < draws or not targets or turn < 1:
        return 0., 0.
    spells = size - lands
    if not 0 <= targets <= spells or lands < 0 or sum(qty for _,qty,_ in outlets) > spells:
        return 0., 0.
    hits = ready = 0
    for n in range(min(lands,draws)+1):
        if n >= cost:
            hits += comb(lands,n) * (comb(spells,draws-n) - comb(spells-targets,draws-n))
        # n lands on the prior turn. The last draw can be the final land.
        take = draws-1-n
        if n+1 < cost or take < 1 or take > spells or turn < 2:
            continue
        budget = min(n,turn-1)
        ways = comb(spells,take) - comb(spells-targets,take)
        if leader is None or leader > budget:
            count = overlap = 0
            for price, qty, both in outlets:
                if price <= budget:
                    count += qty
                    overlap += both
            if count == 0:
                continue
            neither = spells - count - targets + overlap
            if neither < 0:
                continue
            ways -= comb(spells-count,take) - comb(neither,take)
            ways -= overlap * comb(neither,take-1)
        last = size-draws+1 if n >= cost else lands-n
        ready += comb(lands,n) * ways * last
    total = comb(size,draws)
    return hits / total, ready / (draws*total)


def routes(cards, size, lands):
    """Use an independently castable face with an identified nonland recovery type."""
    result = {}
    discard = None
    for i, card in enumerate(cards):
        tags = (card.get("roleTags") or {}).get("Recursion", ())
        if not tags or card["role"] != "main" or "Land" in (_front(card).get("type_line") or "").split():
            continue
        for face in castable_faces(card):
            match = detect(_text(face), frozenset(tags))
            if match:
                break
        else:
            continue
        cost = _cost(face)
        targets = {j for j,c in enumerate(cards) if i != j and match.matches(c)}
        count = sum(cards[j]["quantity"] for j in targets)
        # Target counts include only cards in the library even if opponents'
        # graveyards could also be used. Only the matching face can supply the effect.
        if discard is None:
            discard = {j:price for j,c in enumerate(cards) if (price := _discard(c)) is not None}
        leader = min((price for j,price in discard.items() if cards[j]["role"] in ("commander","partner")), default=None)
        outlets = tuple(sorted((price, cards[j]["quantity"], cards[j]["quantity"] if j in targets else 0)
                               for j,price in discard.items() if j != i and cards[j]["role"] == "main"))
        fit = ready = None
        if match.delay is not None and cost is not None:
            fit, ready = _odds(size-1, lands, cost, 7-match.delay, count, outlets, leader)
        result[i] = dict(kinds=match.kinds, maximum=match.limit, mass=match.multi, scope=match.scope,
                         face=face.get("face_name"), qualifier=match.qualifier, powerLimit=match.power,
                         timing=match.timing, cost=cost, matches=count,
                         targets=sorted({cards[j]["oracleId"] for j in targets}),
                         access=fit, discard=ready if leader is not None or outlets else None,
                         outlets=[cards[j]["card_name"] for j in discard if j != i])
    return result
