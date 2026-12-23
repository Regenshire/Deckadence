"""Paid land-sacrifice draw activations on a stationed commander.

Estimate one activation on the turn after casting. Keep pressure from
the later creature threshold separate from drawing or replacing a land.
"""
import re

from . import discount_lands, mana_base as mana, mana_lands as ml


_DRAW = re.compile(r"^(\d+)\+ \| \{(\d+)\}, \{t\}, sacrifice a land: draw two cards\. "
                   r"you may play an additional land this turn\.", re.M)
_LIMIT = re.compile(r"\bas an additional cost\b|\bcast this spell only\b|\byou can't cast\b|"
                    r"\benters (?:the battlefield )?tapped\b|sacrifice (?:this creature|it) unless")


def _bodies(slots):
    bodies = []
    for i,card in slots:
        line,text,code = mana._front(card)
        power = str(card.get("power") or "")
        if ("creature" not in line.split() or not power.isdigit() or not int(power)
                or _LIMIT.search(text) or not (price:=mana.cost(code))):
            continue
        bodies.append((int(power),i,price))
    return sorted(bodies,reverse=True)


def estimate(cards,leader,size,text):
    m = _DRAW.search(text)
    price = mana.cost(leader.get("mana_cost") or "")
    if not m or not price or not 2<=price[0]<=4 or not re.search(r"^station\b",text,re.M):
        return
    need,fee = map(int,m.groups())
    creature = re.search(r"artifact creature at (\d+)\+",text)
    if not creature or not need or not need<int(creature[1])<=20:
        return
    threshold = int(creature[1])
    turn = price[0]+1
    lands,rocks,_,_ = mana._inputs(cards)
    slots = mana._nonland_slots(cards,lands,rocks)
    if len(lands)+len(slots)!=size:
        return
    hands = mana._hands(size,len(lands))
    history = []
    active,pay = discount_lands.sequence(lands,hands,price,leader["type_line"].lower(),
                                         history=history)
    possible = active & pay((fee,()))
    # One cast per setup turn. The commander takes a turn of its own.
    # Earlier creatures can station on both turns. New ones may station
    # immediately, but must share their mana with the activation cost.
    charged = [possible]+[0]*threshold
    used = {}
    bodies = _bodies(slots)
    for t in (*range(1,turn-1),turn):
        payer = history[t-1][0]
        available = possible
        for power,i,(mv,pips) in bodies:
            mask = available & hands[t][i] & ~used.get(i,0)
            if not mask:
                continue
            mask &= payer((mv+(fee if t==turn else 0),pips))
            if not mask:
                continue
            used[i] = used.get(i,0) | mask
            available &= ~mask
            gain = power if t==turn else 2*power
            for n in range(threshold,0,-1):
                charged[n] |= mask & charged[max(0,n-gain)]
    hit = charged[need]
    # The fifth natural drop may be made before or after the draw.
    # One land beyond the casting turn restores the sacrificed land.
    # Two preserve both it and the regular drop. Do not count a fetched
    # permanent again, or treat a fresh drop as immediate extra mana.
    spent = history[turn-2][1]
    options = []
    reserved = list(spent)
    for i,v in enumerate(lands):
        available = hands[turn+2][i] & ~spent[i]
        if not available or v.entry=="bounce":
            continue
        if v.mana or (v.convert and v.convert[0]==ml.ANY):
            options.append(available)
        elif v.search:
            # Searches must be backed by distinct targets, even when
            # tapped lands would suffice to restore the land count.
            taken = 0
            for j in ml.targets(lands,v.search):
                legal = available & ~taken & ~hands[turn+2][j] & ~reserved[j]
                reserved[j] |= legal
                taken |= legal
            options.append(taken)
    spare = ml.counts(options,2)
    replace = hit & spare[1]
    both = hit & spare[2]
    fresh = sum(((hands[t][i] & ~hands[t-1][i]) & replace).bit_count()
                for i,_ in slots for t in (turn+1,turn+2))
    def chance(bits):
        return bits.bit_count()/mana.TRIALS
    # Convert the extra spells actually seen to effective library slots.
    # This can only offset an existing spell-density loss, never add ramp.
    return dict(kind="station", turn=turn, need=need, threshold=threshold, fee=fee,
                active=chance(active), hit=chance(hit), replace=chance(replace),
                both=chance(both), online=chance(charged[threshold]),
                spells=fresh/mana.TRIALS, density=fresh*size/(mana.TRIALS*(7+turn)),
                cards=chance(replace), units=0.)
