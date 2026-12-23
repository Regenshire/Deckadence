"""Ordered creature and damage payoffs on natural land drops.

A probability here is for a specific card plus any compatible support.
It is not a probability of winning. The two casts may share one turn.
"""
from collections import Counter
from functools import lru_cache
from math import comb
import re

from . import spell_modes

TURNS = tuple(range(2,9))


def _ways(n, k):
    return comb(n,k) if 0 <= k <= n else 0


@lru_cache(maxsize=4096)
def sequence(size, lands, copies, price, options, leader, first, turn, opening=7):
    """Exact unordered opening plus ordered last draw, with disjoint slots.

    copies=0 means the payoff is in the command zone. leader is the
    cheapest qualifying commander if one can instead supply the support.
    first specifies whether to cast the payoff before the support.
    """
    draws = opening + turn
    spells = size-lands
    if (turn < 1 or price > turn or draws>size or not 0<=copies<=spells or
            sum(q for _,q in options)>spells-copies):
        return 0.
    result = 0
    for n in range(max(draws-1-spells,0),min(draws-1,lands)+1):
        # With at most one land drop per turn, the two latest legal turns
        # dominate all earlier orderings regardless of when lands arrived.
        prior = min(n,turn-1) if turn>1 else -1
        count = draws-1-n
        for land in (0,1):
            now = min(n+land,turn)
            if now<price or (land and n>=lands):
                continue
            together = now-price
            maximum = (now if prior>=price else together) if first else max(prior,together)
            cheap = sum(q for fee,q in options if fee<=together)
            eligible = sum(q for fee,q in options if fee<=maximum)
            # Each entry describes the final draw and which group it removes
            # from the earlier population. The last draw could be the only
            # payoff, another copy, the only support, or neither.
            last = [(lands-n,0,0,False)] if land else [
                (copies,1,0,False), (cheap,0,1,True),
                (eligible-cheap,0,1,first), (spells-copies-eligible,0,0,False)]
            for ways,anchor,support,late_ok in last:
                if not ways:
                    continue
                pool = spells-(1-land)
                others = pool-(copies-anchor)
                ready = late_ok or (leader is not None and leader<=maximum)
                # At least one payoff already drawn, or in the command zone.
                total = _ways(pool,count)
                if not ready:
                    total -= _ways(pool-eligible+support,count)
                if copies:
                    total -= _ways(others,count)
                    if not ready:
                        total += _ways(others-eligible+support,count)
                if anchor:
                    # The only payoff was drawn today. A subsequent support
                    # spell must now share the same mana, even if drawn early.
                    limit,qty = (together,cheap) if first else (maximum,eligible)
                    total += _ways(others,count)
                    if leader is None or leader>limit:
                        total -= _ways(others-qty,count)
                result += comb(lands,n)*ways*total
    return result/(comb(size,draws)*draws)


_HIT = re.compile(r"\bdeals? damage equal to [^.\n]*?\bpower to "
                  r"(?:any (?:other )?target|each other creature and each opponent|each opponent|"
                  r"that player|target (?:opponent|player)|defending player|each of up to x targets)\b")
_BOAST = re.compile(r"boast — sacrifice another creature or artifact: [^.\n]*damage equal to "
                    r"(\d+) plus the sacrificed permanent.s mana value to any target")
_TRIGGER = re.compile(r"if that spell.s power is (\d+) or greater, [^.\n]*damage equal to [^.\n]*power to each opponent")


def _ability(text):
    """A printed requirement or board condition, without card-name tests."""
    if match := _BOAST.search(text):
        if re.search(r"(?m)(?:^|, )haste(?:,|$| \()",text):
            return "boast",max(0,5-int(match[1])),"Attack, then sacrifice another creature or artifact"
        return "board",0,"Needs a prior attacker and a separate sacrifice"
    if not _HIT.search(text):
        return None
    if "to each other creature and each opponent" in text and "target creature you control deals" in text:
        return "sweep",5,"Use a creature’s power to hit each opponent"
    if "whenever a creature you control enters, it deals damage equal to its power to any target" in text:
        return "enter",5,"Cast this first, then a creature to deal damage on entry"
    if "whenever you cast a creature spell" in text and (match:=_TRIGGER.search(text)):
        return "cast",int(match[1]),"Cast a creature that meets the printed power requirement"
    if "whenever you cast an instant or sorcery spell" in text and "power to target opponent" in text:
        return "spell",0,"Cast this first, then an instant or sorcery"
    if "enters from your graveyard" in text or "if a card left your graveyard" in text:
        return "grave",0,"Requires a card in the graveyard and a way to move it"
    if "whenever an opponent casts" in text:
        return "board",0,"Depends on an opponent casting a spell"
    if " dies," in text:
        return "board",0,"Requires a death trigger"
    if "number of times" in text and "kicked" in text:
        return "board",0,"Requires at least one kick to deal damage"
    if "sacrifice" in text:
        return "board",0,"One-shot damage requires sacrificing a creature"
    return None


def _front(card):
    return (card.get("faces_json") or [card])[0]


def _price(face):
    code = face.get("mana_cost") or ""
    if not isinstance(code,str) or not code or "{X}" in code:
        return None
    value = spell_modes.minimum(face)
    return int(value) if isinstance(value,(int,float)) and 0<=value<=100 and int(value)==value else None


def _support(card,kind,minimum):
    face = _front(card)
    types = (face.get("type_line") or "").lower().split()
    if "land" in types:
        return None
    cost = _price(face)
    if cost is None:
        return None
    if kind=="spell":
        return cost if set(types).intersection(("instant","sorcery")) else None
    if kind=="boast":
        # Do not assume the pilot is willing to sacrifice a commander.
        if card.get("role")!="main":
            return None
        mv = face.get("mana_value")
        if (set(types).intersection(("artifact","creature")) and
                isinstance(mv,(int,float)) and mv>=minimum):
            return cost
        return None
    power = str(face.get("power") or "")[:6]
    return cost if "creature" in types and power.isdecimal() and int(power)>=minimum else None


def routes(cards,size,lands,recovery,turns=TURNS):
    """One line per slot. Conditional setup gets no independent kill credit."""
    result = {}
    for i,card in enumerate(cards):
        face = _front(card)
        raw = face.get("oracle_text") or face.get("text") or ""
        if "damage equal to" not in raw.lower():
            continue
        for rule in raw.splitlines():
            found = _ability(rule.lower() if "boast" not in rule.lower() else raw.lower())
            if found:
                break
        else:
            continue
        kind,minimum,label = found
        row = dict(kind=kind,rule=rule,label=label,minimum=minimum,access=0.,sources=[])
        result[i] = row
        price = _price(face)
        if kind=="grave":
            # These are candidate mechanisms only. A card still needs to
            # reach the right graveyard, and some routes require a hit.
            bodies = {c["oracleId"] for c in cards if c["role"]=="main" and
                      "Creature" in (_front(c).get("type_line") or "").split()}
            row["sources"] = [cards[j]["card_name"] for j,r in recovery.items()
                              if j!=i and bodies.intersection(r["targets"])]
            continue
        if kind=="board" or price is None:
            continue
        counts = Counter()
        leader = None
        for j,other in enumerate(cards):
            if other["oracleId"]==card["oracleId"]:
                continue
            cost = _support(other,kind,minimum)
            if cost is None:
                continue
            row["sources"].append(other["card_name"])
            if other["role"]=="main":
                counts[cost] += other["quantity"]
            elif other["role"] in ("commander","partner"):
                leader = cost if leader is None else min(leader,cost)
        if not counts and leader is None:
            continue
        options = tuple(sorted(counts.items()))
        copies = sum(c["quantity"] for c in cards if c["role"]=="main" and c["oracleId"]==card["oracleId"])
        first = kind in ("enter","cast","spell")
        odds = [sequence(size,lands,copies,price,options,leader,first,t) for t in turns]
        draws = 14
        if draws<=size and 7 in turns:
            seen = 1-_ways(size-copies,draws)/comb(size,draws) if copies else 1.
            row["access"] = min(1.,odds[turns.index(7)]/seen) if seen else 0.
        row.update(chances=odds,bySeven=odds[turns.index(7)] if 7 in turns else None,leader=leader,price=price)
    return result
