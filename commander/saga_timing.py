"""Mana and natural draws for replaying chapter I, before opponents intervene."""
from collections import Counter
from functools import lru_cache
from math import ceil, comb
import re

from . import spell_modes

_FIRST = re.compile(r"(?im)^I(?:, [IV]+)* \u2014 (.+)$")
_REMOVE = re.compile(r"\b(?:destroy|exile) (?:up to (?:one|two|three) )?target (?:non\w+ )?"
                     r"(?:artifact|creature|enchantment|permanent|planeswalker)\b",re.I)
_REWIND = re.compile(r"whenever [^.\n]* attacks, (?:you may )?remove a lore counter from each "
                     r"(?:of any number of )?sagas? you control", re.I)


def rewinds(text):
    return bool(_REWIND.search(text))


def chapter(card):
    face = (card.get("faces_json") or [card])[0]
    if "Saga" not in (face.get("type_line") or "").split():
        return None
    text = face.get("oracle_text") or face.get("text") or ""
    first = _FIRST.search(text)
    if not first or not re.search(r"(?im)^(?:I, |II(?:,| ))",text):
        return None
    rules = first[1]
    removal = bool(_REMOVE.search(rules) and not re.search(
        r"\bat random\b|you control|an opponent chooses|\bunless\b|^if ",rules,re.I))
    return dict(text=rules, removal=removal)


def _plan(card):
    face = (card.get("faces_json") or [card])[0]
    line = (face.get("type_line") or "").lower().split()
    text = (face.get("oracle_text") or face.get("text") or "").lower()
    if "creature" in line and "defender" not in text:
        if (re.search(r"whenever [^.,\n]+ attacks, exile up to one other target nonland permanent\.",text)
                and "at the beginning of the next end step, return that card to the battlefield" in text):
            return "blink",0
        if re.search(r"whenever [^.,\n]+ deals combat damage to a player, you may create a token "
                     r"that's a copy of a nonlegendary enchantment you control", text):
            return "copy",0
    # The harnessed ability needs both an earlier cast and a separate payment.
    cost = re.search(r"(?m)^((?:\{(?:\d+|[wubrgc])\})+), \{t\}: harness ",text)
    if cost and "at the beginning of your end step, exile up to one other target nonland permanent you control, then return that card" in text:
        return "harness",sum(int(x) if x.isdigit() else 1 for x in re.findall(r"\{(\w+)\}",cost[1]))
    return None


@lru_cache(maxsize=2048)
def pair(size, lands, turn, copies, cost, targets, fee=0, opening=7):
    """First have mana for the enabler, then a compatible Saga on a later turn.

    Count the previous hand by land count, and split its next draw into a
    land, a first available target, or another nonland. For a harness route,
    reserve an additional turn for the activation and its final land drop.
    """
    play = turn - bool(fee)
    drawn = opening + play - 1
    if cost > play-1 or play < 2 or turn < fee or opening+turn > size:
        return 0.
    spells = size-lands
    if not copies or not targets or copies + sum(n for _,n in targets) > spells:
        return 0.
    hits = 0
    for count in range(cost,min(lands,drawn)+1):
        take = drawn-count
        if take < 1 or take > spells:
            continue
        any_source = comb(spells,take) - comb(spells-copies,take)
        for land in (0,1):
            budget = min(play,count+land)
            hits_by_cost = sum(n for price,n in targets if price<=budget)
            if not hits_by_cost:
                continue
            # Prior hands with a source but no affordable target yet.
            missing = comb(spells-hits_by_cost,take)-comb(spells-hits_by_cost-copies,take)
            choices = lands-count if land else spells-take
            ways = (any_source-missing)*choices
            if not land:
                ways += missing*hits_by_cost
            if fee:
                after = count+land
                if after+1<fee:
                    continue
                ways *= size-drawn-1 if after>=fee else lands-after
            hits += comb(lands,count)*ways
    denom = comb(size,drawn)*(size-drawn)
    if fee:
        denom *= size-drawn-1
    return hits/denom


def alternatives(cards, spells, chapters, turns, size, lands):
    """One independent row per enabler, never added together as disjoint chances."""
    rows = []
    for i, cost in spells.items():
        if cost is None or i in chapters:
            continue
        plan = _plan(cards[i])
        if plan is None:
            continue
        kind, fee = plan
        eligible = [j for j in chapters if kind != "copy" or
                    "Legendary" not in cards[j]["type_line"].split(" // ")[0].split()]
        if not eligible:
            continue
        prices = Counter()
        for j in eligible:
            prices[spells[j]] += cards[j]["quantity"]
        targets = tuple(sorted(prices.items()))
        odds = [pair(size,lands,t,cards[i]["quantity"],cost,targets,fee) for t in turns]
        rows.append(dict(kind=kind, index=i, fee=fee, indices=eligible, count=sum(prices.values()), chances=odds))
    return rows


def fixed_cost(card):
    """The cost of a spell's front face, excluding X and missing costs."""
    face = (card.get("faces_json") or [card])[0]
    mv = spell_modes.minimum(face)
    cost = face.get("mana_cost") or ""
    if not cost or mv is None or "{X}" in cost or mv < 0:
        return None
    return ceil(mv)


def backups(cards, commanders, size, turn=7):
    """Conditional win support when the commander normally rewinds Sagas.

    The backup can work independently. Do not add to the count of spells
    that benefit from having the commander available in the command zone.
    """
    if not any(rewinds(c.get("text") or "") for c in commanders) or size < 7+turn:
        return {}
    spells = {i:fixed_cost(c) for i,c in enumerate(cards) if c["role"]=="main"
              and "Land" not in c["type_line"].split(" // ")[0].split()}
    lands = size-sum(cards[i]["quantity"] for i in spells)
    chapters = {i for i,mv in spells.items() if mv is not None and chapter(cards[i])}
    if not chapters:
        return {}
    result = {}
    for row in alternatives(cards,spells,chapters,(turn,),size,lands):
        i = row["index"]
        access = row["chances"][0]
        drawn = 1-comb(size-cards[i]["quantity"],turn+7)/comb(size,turn+7)
        if access and drawn:
            result[i] = dict(kind=row["kind"], fee=row["fee"], count=row["count"], chance=access,
                             support=min(1.,access/drawn))
    return result
