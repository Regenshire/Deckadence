"""Resolve direct acceleration separately from conditional ramp and discounts."""
import re
from functools import lru_cache
from math import comb
from typing import NamedTuple

from .mana_lands import OPPONENT
from . import opening_mana, board_mana


class Source(NamedTuple):
    reason: str
    # Lowest mana budget we are prepared to assume for a separate +1 mana.
    # None means no generic credit in the access estimate.
    budget: int | None = None
    reusable: bool = True
    fast: bool = False


def source(card):
    face = (card.get("faces_json") or [card])[0]
    return classify((face.get("oracle_text") or face.get("text") or "").lower(),
                    (face.get("type_line") or "").lower(), face.get("mana_value"),
                    face.get("mana_cost") or "")


# Only standalone mana activations whose full spending rule is understood.
LIFE_MANA = re.compile(r"(?m)^\{t\}, pay ([12]) life: add one mana of any color\.$")
TREASURE = re.compile(r"(?m)^\{t\}: create a treasure token\.(?: \([^()\n]*\))? *$")
MINIMUM = re.compile(r"(?m)^\{t\}: add ((?:\{[wubrgc]\})+)\. spend this mana only to cast spells with "
                     r"mana value (\d+) or greater( or spells with \{x\} in their mana costs)?\.$")
SYMBOLS = re.compile(r"(?m)^\{t\}: add ((?:\{[wubrg]\})+)\. this mana can.t be spent to pay generic mana costs\.$")


@lru_cache(maxsize=4096)
def classify(text, line, mv, mana):
    if (mv is not None and mv>=0 and "{X}" in (mana or "")
            and re.fullmatch(r"(?:\{(?:X|[WUBRGC]|\d{1,2})\})+",mana)
            and re.search(r"(?m)^this (?:artifact|enchantment) enters with x charge counters on it\.",text)):
        budget = int(mv)+mana.count("{X}")
        if re.search(r"(?m)^\{t\}: choose a color\. add one mana of that color for each charge counter on this artifact\.$",text):
            return Source("Charge mana",budget)
        if re.search(r"(?m)^remove a charge counter from this enchantment: add one mana of any color\.",text):
            return Source("Stored X counter",budget,reusable=False)
    if mv is None or not mana or "{X}" in mana or mv < 0:
        return Source("Variable or unknown cost")
    if "land" in line.split():
        return Source("Land slot")
    mv = int(mv)
    if "creature" in line.split() and re.search(
            r'(?m)^creatures you control have ["“]\{t\}: add one mana of any color\.["”]$',text):
        return Source("Grants itself mana",mv)
    # A possible fast start still needs a separate card. The curve solver
    # checks that payment. Do not also count an unconditional generic +1.
    if mv==0 and (role:=board_mana.kind(text)) in (board_mana.AMBER, board_mana.METAL):
        return Source(role, fast=True)
    if mv==0 and opening_mana.discard_land(text):
        return Source("Discard a land", fast=True)
    if mv==0 and opening_mana.imprint(text):
        return Source("Imprint a colored nonartifact, nonland card", fast=True)
    # Keep reminder text such as a Treasure's activation out of the search.
    text = re.sub(r"\([^()]*\)", "", text)
    if re.search(r"don't lose unspent|doesn't empty", text) and not re.search(r"\badd(?:s)? ", text):
        return Source("Stored mana")
    if re.search(r"(?:return|put) [^.\n]*permanent card [^.\n]*graveyard", text) and not re.search(
            r"\blands?\b|\badd(?:s)? |treasure token", text):
        return Source("Generic recursion")
    if re.search(r"you may play an additional land|put [^.\n]*land cards? from your hand", text):
        return Source("Extra land from hand")
    if re.search(r"^enchant (?:land|forest)\n", text) and "tapped for mana" in text and "adds an additional" in text:
        return Source("Enchanted land", mv)
    if re.search(r"^(?:when [^,\n]+ enters, )?(?:you may )?search your library for [^.\n]*"
                 r"\b(?:lands?|forest|island|plains|mountain|swamp)\b[^.\n]*onto the battlefield", text, re.M):
        if not re.search(r"as an additional cost [^.\n]*sacrifice|unless [^.\n]*controls more lands", text):
            return Source("Land from library", mv)
    land_search = re.search(r"^(?:\{(\d+)\}, )?(?:\{t\}, )?sacrifice this (?:creature|artifact): "
                            r"search your library for [^.\n]*\bland\b[^.\n]*onto the battlefield", text, re.M)
    if land_search:
        return Source("Land from sacrifice", max(mv, int(land_search[1] or 0)))
    if "multikicker {2}" in text and "charge counter" in text and "for each charge counter" in text:
        return Source("Kicked once", mv + 2)
    if "sunburst" in text and "remove a charge counter from this artifact: add" in text:
        return Source("Stored counter", mv, reusable=False)
    if re.search(r"^when [^,\n]+ enters, create (?:a|two) treasure tokens?\.", text, re.M):
        return Source("Treasure on entry", mv, reusable=False)
    if ("when this creature enters, create a food token" in text
            and "{t}, sacrifice a food: add " in text):
        return Source("Food on entry", mv, reusable=False)
    if (re.search(r"when this creature enters, put \w+ -1/-1 counters on target creature you control", text)
            and "{t}, remove a -1/-1 counter from this creature: add " in text):
        return Source("Counter on entry", mv)
    if (re.search(r"(?m)^\{t\}: for each color among permanents you control, add one mana of that color\.$",text)
            and re.search(r"\{[WUBRG]\}",mana) and "devoid" not in text):
        return Source("Own colors",mv)
    if re.match(r"^add (?:\{[wubrgc]\}){2,}\.", text) and "spend this mana only" not in text:
        # Burst mana helps Speed but cannot be saved across turns.
        return Source("Ritual", fast=text.split(".",1)[0].count("{") > mv)
    if OPPONENT.search(text):
        return Source("Requires an opponent’s land",mv)
    if LIFE_MANA.search(text):
        return Source("Pay life to add mana",mv)
    if TREASURE.search(text):
        return Source("Tap to create a Treasure",mv)
    if MINIMUM.search(text) or SYMBOLS.search(text):
        return Source("Restricted or scaling mana")
    # Require an independently usable, net-positive mode. A different mode
    # on the same permanent may still restrict spending or just fix colors.
    restricted = filtered = False
    for ability in text.splitlines():
        # Count the producer itself only where its printed type or keyword qualifies.
        if not re.search(r"spend (?:this|that) mana only|activate only|unless", ability):
            tribe = re.match(r"^\{t\}: add \{[wubrgc]\} for each (\w+) (?:you control|on the battlefield)\.", ability)
            sacrifice = re.match(r"^sacrifice an? (\w+): add \{[wubrgc]\}\.", ability)
            if (tribe and tribe[1] in line.split()) or (sacrifice and sacrifice[1] in line.split()):
                return Source("Counts itself", mv, reusable=not sacrifice)
            if ("for each creature you control with defender." in ability
                    and ability.startswith("{t}: add ") and "defender" in text.splitlines()):
                return Source("Counts itself", mv)
        match = re.match(r"^(?:\{(\d+)\}, )?(?:\{t\}(?:, mill a card)?|put a -0/-1 counter on this creature): "
                         r"add ((?:\{[wubrgc]\})+|(?:one|two|three) mana)", ability)
        if not match:
            continue
        if re.search(r"spend (?:this|that) mana only|activate only (?:if|during)|unless|for each", ability):
            restricted = True
            continue
        amount = match[2].count("{") or {"one":1,"two":2,"three":3}[match[2].split()[0]]
        activation = int(match[1] or 0)
        if amount > activation:
            immediate = ("creature" not in line.split() or "haste" in text.splitlines())
            fast = immediate and amount - activation > mv and "enters tapped" not in text
            return Source("Net mana", max(mv, activation), fast=fast)
        filtered = True
    if restricted or "spend this mana only" in text:
        return Source("Restricted or scaling mana")
    if filtered:
        return Source("Filter")
    if re.search(r"cost [^.\n]*less to cast|have (?:convoke|affinity|improvise)", text):
        return Source("Cost reduction")
    if re.search(r"when(?:ever)? [^.\n]*(?:attacks|combat damage)|at the beginning of combat", text):
        return Source("Combat")
    if "when" not in text and re.match(r"^add ", text):
        return Source("Ritual")
    return Source("Other setup")


COLORS = dict(white="W", blue="U", black="B", red="R", green="G")


@lru_cache(maxsize=1024)
def _restriction(text):
    if rule := MINIMUM.search(text):
        return ("value",int(rule[2]),bool(rule[3])),False,0
    if rule := SYMBOLS.search(text):
        return ("symbols",rule[1].upper()),False,0
    """Return target types for supported static discounts or restricted taps."""
    if not re.search(r"level \d", text):
        clause = re.search(r"^([a-z]+(?: and [a-z]+)?) spells you cast cost \{[1-9]\d*\} less to cast\.", text, re.M)
        if clause:
            return tuple(clause[1].split(" and ")), True, 0
    for clause in re.finditer(r"^(?:\{(\d+)\}, )?\{t\}: add ((?:\{[wubrgc]\})+|(?:one|two|three) mana[^.\n]*)\. "
                              r"spend this mana only to cast (?:an? )?([a-z]+) spells?(?:\.| or activate)", text, re.M):
        amount = clause[2].count("{") or {"one":1, "two":2, "three":3}[clause[2].split()[0]]
        activation = int(clause[1] or 0)
        if amount > activation:
            return (clause[3],), False, activation
    return None


def _matches(rule, target):
    terms, discount, _ = rule
    types = (target.get("type_line") or "").lower().split(" // ")[0].split()
    cost = (target.get("mana_cost") or "").split(" // ")[0]
    if not cost or "land" in types or target.get("layout") in ("split", "adventure", "modal_dfc"):
        return False
    if terms[0]=="value":
        mv = target.get("mana_value")
        return bool((terms[2] and "{X}" in cost) or (isinstance(mv,(float,int)) and mv>=terms[1]))
    if "{X}" in cost:
        return False
    if terms[0]=="symbols":
        return any(c in terms[1] for pip in re.findall(r"\{([WUBRG](?:/[WUBRG])?)\}",cost) for c in pip if c!="/")
    if discount and not re.search(r"\{[1-9]\d*\}", cost):
        return False
    for term in terms:
        # Actual spell color, never color identity from activation costs.
        if term in COLORS:
            if COLORS[term] in (target.get("colors") or ()):
                return True
        elif term in types or (term == "noncreature" and "creature" not in types):
            return True
    return False


class Payment(NamedTuple):
    ability: Source
    targets: frozenset | None = None
    library: int = 0
    leaders: tuple = ()
    coverage: float = 1.

    def accepts(self, card):
        return self.targets is None or card["oracleId"] in self.targets


def _has_land(cards, origin):
    """A library search or Aura cannot add mana without an eligible land."""
    text = (origin.get("text") or "").lower()
    query = re.search(r"search your library for ([^.\n]*?) cards?\b|enchant (forest|land)\b", text)
    if not query:
        return True
    request = query[1] or query[2]
    types = set(re.findall(r"\b(?:forest|island|plains|mountain|swamp)\b", request))
    for c in cards:
        if c["role"] != "main":
            continue
        words = (c.get("type_line") or "").lower().split(" // ")[0].split()
        if "land" not in words or ("basic" in request and "basic" not in words):
            continue
        if not types or types.intersection(words):
            return True
    return False


def payment(cards, i, size):
    """Resolve once per source. A restricted producer only pays for compatible spells."""
    origin = cards[i]
    ability = source(origin)
    if ability.reason in ("Land from library", "Land from sacrifice", "Enchanted land") and not _has_land(cards, origin):
        return Payment(Source("No eligible land"), coverage=0.)
    if ability.reason in board_mana.NEED:
        return Payment(ability,coverage=board_mana.coverage(cards,origin,ability.reason,size))
    if ability.reason in ("Discard a land","Imprint a colored nonartifact, nonland card"):
        discard=ability.reason=="Discard a land"
        # Conditional on seeing this producer in ten cards. Discarding
        # the only land can fix colors but cannot accelerate a land drop.
        hits=sum(c["quantity"] for c in cards if c["role"]=="main" and c is not origin
                 and (("land" in opening_mana.front_types(c)) if discard else opening_mana.imprint_colors(c)))
        total=size-int(origin["role"]=="main")
        other=min(10-int(origin["role"]=="main"),total)
        miss=sum(comb(hits,k)*comb(total-hits,other-k) for k in range(min(other+1,2 if discard else 1)))
        return Payment(ability,library=hits,coverage=1-miss/comb(total,other))
    if ability.reason not in ("Cost reduction", "Restricted or scaling mana"):
        return Payment(ability)
    face = (origin.get("faces_json") or [origin])[0]
    rule = _restriction((face.get("oracle_text") or face.get("text") or "").lower())
    if not rule or face.get("mana_value") is None:
        return Payment(ability)
    hits = [c for c in cards if c["oracleId"] != origin["oracleId"] and _matches(rule,c)]
    slots = sum(c["quantity"] for c in hits if c["role"]=="main")
    leaders = tuple(c["card_name"] for c in hits if c["role"] in ("commander","partner"))
    # Chance of having any other matching card by turn seven, conditional on
    # seeing this source. A compatible commander is already available.
    in_hand = int(origin["role"]=="main")
    total = size - in_hand
    draw = min(14 - in_hand, total)
    coverage = 1. if leaders else 1 - comb(total - slots,draw)/comb(total,draw)
    ability = ability._replace(budget=max(rule[2],int(face["mana_value"])))
    return Payment(ability, frozenset(c["oracleId"] for c in hits), slots, leaders, coverage)


def can_help(pay, leader, follow, leader_cost, follow_cost):
    """A shortfall on both turns needs a reusable source legal for both spells."""
    if leader_cost >= follow_cost and not pay.accepts(leader):
        return False
    if follow_cost >= leader_cost and not pay.accepts(follow):
        return False
    return leader_cost != follow_cost or pay.ability.reusable


def usable(cards, payments, held, leader, leader_cost, follow_cost):
    """Count distinct sources that can close a one-mana shortfall on separate turns."""
    count = 0
    for i, pay in payments.items():
        origin = cards[i]
        if (i == held or origin["role"] != "main" or pay.ability.budget is None
                or pay.ability.budget > 2):
            continue
        if can_help(pay, leader, cards[held], leader_cost, follow_cost):
            count += origin["quantity"]
    return count

def funded_hands(left, draws, reachable, generic, restricted):
    """Draws containing any legal source/payoff pair. The two groups are disjoint.

    Every payable payoff is a bit in a mask. Count hands with an unrestricted
    source first. Then count the remaining hands by the union of the payoffs
    funded by their exact subset of restricted sources.
    """
    if not reachable or draws < 2 or not (generic or restricted):
        return 0
    targets = reachable.bit_count()
    limited = [m & reachable for m in restricted if m & reachable]
    generic += limited.count(reachable)
    total = (comb(left, draws) - comb(left-targets, draws)
             - comb(left-generic, draws) + comb(left-generic-targets, draws))
    remaining = left - generic
    states = {(0, 0): 1}
    # The study lists typically need zero or one distinct restriction. On
    # pathological inputs keep a lower bound by treating later sources as
    # blanks, instead of expanding the number of states without limit.
    for mask in sorted((m for m in limited if m != reachable), key=lambda m: (-m.bit_count(), m)):
        if len(states) >= 4096:
            break
        remaining -= 1
        for (covered, used), ways in tuple(states.items()):
            if used + 1 < draws:
                key = (covered | mask, used + 1)
                states[key] = states.get(key, 0) + ways
    for (covered, used), ways in states.items():
        if covered:
            total += ways * (comb(remaining, draws-used) - comb(remaining-covered.bit_count(), draws-used))
    return total
