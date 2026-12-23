"""Separate mana to draw and deploy a payoff from actually winning with it."""
from functools import lru_cache
from math import ceil, comb
import re

from . import spell_modes


# Evaluate the relevant ability, not the first colon on a permanent.
_PRESSURE = re.compile(
    r"you win the game|each opponent loses (?:x|life equal|half)|"
    r"(?:that much|x|[4-9]|\d\d+) damage to each opponent|additional combat phase|"
    r"whenever this creature attacks, [^.\n]*create a token that's a copy of this creature|"
    r"whenever [^.\n]* attacks, [^.\n]*double strike|"
    r"whenever you attack, put [^.\n]*counter[s]? on each [^.\n]*creatures you control|"
    r"at the beginning of your next end step, [^.\n]*damage to each opponent|"
    r"(?:creatures|artifacts) you control [^.\n]*(?:\+[2-9x]/|double strike|trample|base power and toughness x/x)")
_MANA = re.compile(r"(?:\{(?:\d{1,2}|[wubrgc]|[wubrg]/[wubrg])\})+")
_LOYALTY = re.compile(r"^[−-](\d{1,2}): ")
_HASTE = re.compile(r"(?:^|\n|, )haste(?:$|\n|,| \()")


def opponent_combat(text):
    """A spell restricted to an opponent's turn cannot give us another attack."""
    return "additional combat phase" in text and bool(re.search(
        r"cast [^.\n]+ only [^.\n]*opponent(?:['’]s|s['’]) (?:turn|combat phase)",text))


def _attack(card,line):
    """Distinguish the source attacking from an attack by other creatures."""
    clause = line.split(" — ",1)[-1]
    name = (card.get("card_name") or "").lower().split(" // ")[0]
    names = {"this creature",name,name.split(",")[0]}
    own = any(clause.startswith(("whenever "+n+" attacks","whenever "+n+" deals combat damage to a player"))
              for n in names if n)
    if "exert it as it attacks" in clause:
        own = True
    damage = "combat damage to a player" in clause
    if not own and not re.match(r"^when(?:ever)? [^.\n]*?(?:\battacks?\b|combat damage to a player)",clause):
        return None
    return own,damage


def _activation(cost):
    """Return the mana amount and tap requirement. Preserve other costs in the displayed rule."""
    fee, taps = 0, False
    for part in cost.split(", "):
        if part == "{t}":
            taps = True
        elif _MANA.fullmatch(part):
            fee += sum(int(s) if s.isdecimal() else 1 for s in re.findall(r"\{([^}]+)\}",part))
        elif not part.startswith(("sacrifice ", "untap ", "discard ", "exile ", "pay ", "remove ")):
            return None
    return fee, taps


def window(card):
    """Identify gated finishing effects from one printed front face.

    The timing calculation can prove card and mana availability. Keep the
    actual Oracle condition visible even if no turn can be inferred.
    """
    mv = card.get("mana_value")
    mana = card.get("mana_cost") or ""
    if not mana or mv is None or mv<0 or card.get("layout") in ("split","adventure"):
        return None
    types = (card.get("type_line") or "").lower().split(" // ")[0].split()
    text = card.get("text") or ""
    if not _PRESSURE.search(text.lower()) or opponent_combat(text.lower()):
        return None
    choices = spell_modes.spree(card)
    if choices is not None:
        # Use the actual finishing option, even if another effect is cheaper.
        candidates = [m for m in choices if _PRESSURE.search(m.effect.lower())]
        if not candidates:
            return None
        choice = min(candidates,key=lambda m:m.value)
        return dict(kind="spree",label=f"Spree · {choice.value} mana for this mode",
                    rule=f"{mana} + {choice.extra} — {choice.effect}",price=choice.value,
                    fee=0,wait=False,condition="if " in choice.effect.lower(),earliest=choice.value)
    for rule in text.splitlines():
        line = rule.lower()
        if not _PRESSURE.search(line):
            continue
        def result(kind, label, *, fee=0, wait=False, condition=False, measurable=True, x=0):
            price = ceil(mv) + x*mana.count("{X}")
            # One mana per land. If the first payment uses all mana,
            # even a nontapping activation may need the next turn.
            earliest = max(price+1,fee)
            if not wait:
                earliest = min(price+fee,earliest)
            return dict(kind=kind, label=label, rule=rule, price=price, fee=fee, wait=wait,
                        condition=condition, earliest=earliest if measurable else None)
        if "{X}" in mana:
            threshold = re.search(r"if x is (\d{1,2}) or (?:more|greater),",line)
            if threshold:
                x = int(threshold[1])
                return result("threshold",f"Printed threshold at X = {x}",x=x)
            if re.search(r"each opponent loses x life|deals x damage to each opponent",line):
                return result("variable","X = 1 for the first point of life loss or damage",x=1)
            return result("variable","Variable cost depends on the board",condition=True,measurable=False)
        loyalty = _LOYALTY.match(line)
        if loyalty:
            return result("loyalty",f"Requires {loyalty[1]} loyalty",condition=True,measurable=False)
        win = "you win the game" in line
        if ": " in line and not line.startswith(("whenever ","when ","at ")):
            payment = _activation(line.split(": ",1)[0])
            if not payment:
                return result("condition","Check the additional costs",condition=True,measurable=False)
            fee, tap = payment
            wait = tap and "creature" in types and not _HASTE.search(text.lower())
            label = f"Cast for {ceil(mv)} mana, then activate for {fee}"
            if wait:
                label += " on a later turn"
            return result("activate", label, fee=fee, wait=wait, condition=win)
        if line.startswith("at the beginning of your upkeep"):
            return result("upkeep","Must be in play before upkeep",wait=True,condition=True)
        if line.startswith(("at the beginning of your end step","at the beginning of each end step")):
            return result("endStep","Check the condition at the end step",condition=True)
        if "at the beginning of your next end step" in line and "enters or attacks" in line:
            return result("endStep","Entry or attack sets up the next end step",condition=True)
        if "additional combat phase" in line and "only the chosen creatures can attack" in line:
            return result("targets","Only the chosen creatures can attack again",condition=True)
        if ("target" in line and "from your graveyard" in line and
                "deals combat damage to a player" in line and "copy" in line):
            return result("damage","Needs a graveyard target and combat damage for the copy",condition=True)
        trigger = _attack(card,line)
        if trigger:
            own,damage = trigger
            wait = own and not _HASTE.search(text.lower())
            need = re.search(r"\byou may pay ([^.,]+)",line)
            fee = 0
            if need:
                if not _MANA.fullmatch(need[1]):
                    return result("attack","Check the attack payment",condition=True,measurable=False)
                fee = _activation(need[1])[0]
            if damage:
                label = "This creature must connect" if own else "Requires combat damage to a player"
            elif own:
                label = "Attack with this creature"
            else:
                label = "Requires a qualifying attack"
            if fee:
                label += f" and pay {fee} mana"
            if wait:
                label += " on a later turn"
            target = "target creature defending player controls" in line
            if target:
                label += " with a legal target on the defending player's board"
            return result("attack",label,fee=fee,wait=wait,
                          condition=target or win or damage or not own or ", if " in line or "if you control " in line)
        if "additional combat phase" in line and "landfall" in line:
            return result("landfall","Requires a land entering during your main phase",
                          condition=True,measurable=False)
        if win:
            return result("condition","Requires the printed win condition",condition=True,measurable=False)
    return None


@lru_cache(maxsize=4096)
def available(size, lands, copies, price, fee, wait, turn, opening=7):
    """Exact probability for one route, sampling the last draw separately.

    Deploy on an earlier turn and activate today, or pay both today if
    allowed. Hands satisfying both routes count only once. Ignore colors,
    board state and disruption, just like the other land-only rows.
    """
    draws = opening + turn
    spells = size-lands
    if draws>size or not 0<copies<=spells or turn<max(price,fee):
        return 0.
    hits = 0
    for n in range(max(price,fee,draws-spells),min(lands,draws)+1):
        k = draws-n
        if not k:
            continue
        ways = comb(spells,k)-comb(spells-copies,k)
        if not wait and min(turn,n)>=price+fee:
            valid = ways*draws
        elif turn>price:
            # The last draw cannot be the only copy of the payoff, nor
            # can it be the land needed to cast that payoff last turn.
            valid = ways*(draws-(n if n==price else 0))-copies*comb(spells-copies,k-1)
        else:
            continue
        hits += comb(lands,n)*valid
    return hits/(draws*comb(size,draws))


def combat_cost(card):
    """Mana and cast deadline for one extra combat. Do not infer successful hits."""
    gate = window(card)
    if gate:
        if gate["earliest"] is None:
            return None
        return gate["price"],gate["fee"],gate["wait"]
    price = spell_modes.minimum(card)
    return (ceil(price),0,False) if price is not None and price>=0 else None


@lru_cache(maxsize=2048)
def extra_attack(size,lands,leader,options,turn,opening=7):
    """Chance of a prior commander and at least one affordable extra combat.

    Only the last two draws need individual ordering. The commander starts
    available, so the two spells can use the latest legal turns. For a
    given land sequence, each option then has exactly one latest draw.
    Count the complement to avoid double credit when several options work.
    """
    first = opening + turn - 2
    if turn < 2 or turn<=leader or first+2>size or not options:
        return 0.
    spells = size-lands
    hits = 0
    for n in range(max(0,first-spells),min(first,lands)+1):
        drawn = first-n
        for last_land in (0,1):
            before = min(turn-1,n+last_land)
            if before<leader:
                continue
            early = min(turn-2,n) if turn>2 else -1
            for now_land in (0,1):
                now = min(turn,n+last_land+now_land)
                land_ways = comb(lands,n)
                if last_land:
                    land_ways *= lands-n
                if now_land:
                    land_ways *= lands-n-last_land
                if not land_ways:
                    continue
                deadlines = [0,0,0]
                for price,fee,wait,copies in options:
                    if now<fee:
                        continue
                    if not wait and now>=price+fee:
                        deadlines[2] += copies
                    elif before>=leader+price or (early>=leader and before>=price):
                        deadlines[1] += copies
                    elif early>=price:
                        deadlines[0] += copies
                if not any(deadlines):
                    continue
                # To miss, no suitable card may have been drawn at or
                # before its deadline. Expired options become ordinary draws.
                total = comb(spells,drawn)
                misses = comb(spells-sum(deadlines),drawn)
                remaining = spells-drawn
                if not last_land:
                    total *= remaining
                    misses *= max(0,remaining-deadlines[1]-deadlines[2])
                    remaining -= 1
                if not now_land:
                    total *= remaining
                    misses *= max(0,remaining-deadlines[2])
                hits += land_ways * (total-misses)
    return hits / (comb(size,first)*(size-first)*(size-first-1))


def estimates(cards, windows, size, lands, turns):
    result = []
    for oid, info in windows.items():
        indices = [i for i,c in enumerate(cards) if c.get("oracleId")==oid and c.get("role")=="main"]
        if not indices:
            continue
        row = dict(index=indices[0], **info)
        if info["earliest"] is not None and info["earliest"]<=max(turns):
            qty = sum(cards[i]["quantity"] for i in indices)
            row["chances"] = [available(size,lands,qty,info["price"],info["fee"],info["wait"],t) for t in turns]
        result.append(row)
    return result
