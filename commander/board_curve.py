"""In-play support for conditional artifact mana. Lands use scaling_curve.

Use the same physical deals as the land solver. Nonzero spells need land
mana on an earlier turn. Two support spells can share a turn only if they
can both be paid. The curve model uses one accelerator at a time.
"""
from functools import lru_cache
from typing import NamedTuple

from . import board_mana as board
from .mana_lands import ANY, FULL, mask


class Support(NamedTuple):
    index: int           # Negative for a commander
    oid: str
    price: tuple
    permitted: int
    colors: int
    land: bool = False


def support_solver(lands, rocks, hands, slots, permits, paid, entry, compatible, requirements):
    active = {m.reserve for modes,_,_ in rocks for m in modes if m.reserve in board.NEED}
    if not active:
        return None
    options = {role:[] for role in active}
    for i, card, price, line in slots:
        for role in active:
            if board.matches(card, role):
                options[role].append(Support(i, card["oracleId"], price, permits(line),
                                             mask(board.colors(card)) if role==board.AMBER else 0))
    for i, v in enumerate(lands):
        if board.METAL in active and v.artifact:
            options[board.METAL].append(Support(i, "", (0,()), 0, 0, True))

    @lru_cache(None)
    def seen(slot, turn):
        if slot.index < 0:
            return FULL
        return hands[turn][slot.index]

    @lru_cache(None)
    def cast(slot, turn):
        if turn < 1 or slot.price[0] > turn:
            return 0
        return seen(slot,turn) & paid(turn,slot.price,slot.permitted)

    @lru_cache(None)
    def together(a,b,turn):
        # Both zero-cost supports may be placed on the payment turn.
        if not a.price[0] or not b.price[0]:
            return FULL
        if turn < 3:
            return 0
        # Each is already checked for deployment by turn t-1.
        earlier = cast(a,turn-2) | cast(b,turn-2)
        combined = (a.price[0]+b.price[0], tuple(sorted(a.price[1]+b.price[1])))
        if combined[0] <= turn-1:
            earlier |= paid(turn-1, combined, a.permitted & b.permitted)
        return earlier

    @lru_cache(None)
    def available(slot, price, permitted, outputs, drops, t):
        # A free support card can arrive on the same turn as the source.
        valid = cast(slot, t-1 if slot.price[0] else t)
        if not valid:
            return 0
        if slot.land:
            # A creature land is a body even before it can tap. If all
            # drops are needed to cast the setup spell it enters afterward.
            return valid
        for left,n in requirements(slot.price):
            if left == ANY:
                continue
            for right,k in requirements(price):
                if right == ANY or left & right == left:
                    continue
                missing = k - sum(bool(m & right) for m in outputs)
                if missing > 0:
                    valid &= compatible(t,left,n,right,missing,slot.permitted,permitted,drops)
        return valid

    @lru_cache(None)
    def fixed_lands(price, permitted, outputs, drops, indices, t):
        """A supporting land takes a drop even when it cannot pay a required pip."""
        if len(indices)>drops:
            return 0
        ok = FULL
        for u,n in requirements(price):
            must = n - sum(bool(m & u) for m in outputs) - (drops-len(indices))
            if must <= 0:
                continue
            matches = [entry(i,t)[0] for i in indices if
                       (lands[i].mana | (lands[i].extra if permitted & (1<<i) else 0)) & u]
            if len(matches)<must:
                return 0
            ok &= matches[0] if len(matches)==1 else (
                (matches[0] | matches[1]) if must==1 else (matches[0] & matches[1]))
        return ok

    # A card that cannot serve this role does not need a separate cache
    # entry for its exclusion. Mana-only tests share a single color mask.
    ids = {role:{s.oid for s in choices} for role,choices in options.items()}

    def select(role, price, permitted, outputs, skip, source, turn=None):
        if skip not in ids[role]:
            skip = None
        if role==board.AMBER and not price[1]:
            outputs = (ANY,)
        return ways(role,price,permitted,outputs,skip,source,turn or price[0])

    @lru_cache(None)
    def ways(role, price, permitted, outputs, skip, source, t):
        drops = t
        need = board.NEED[role]
        if any(k - sum(bool(out & u) for out in outputs)>drops for u,k in requirements(price)):
            return 0
        eligible = []
        total = 0
        for slot in options.get(role, ()):
            if slot.index==source or (skip and slot.oid==skip):
                continue
            if role==board.AMBER and not slot.colors & outputs[0]:
                continue
            hits = available(slot, price, permitted, outputs, drops, t)
            if not hits:
                continue
            if need==1:
                if slot.land:
                    hits &= fixed_lands(price,permitted,outputs,drops,(slot.index,),t)
                total |= hits
                continue
            for other, previous in eligible:
                pair = hits & previous & ~total
                if not pair:
                    continue
                pair &= together(slot,other,t)
                if pair and (slot.land or other.land):
                    indices = tuple(x.index for x in (slot,other) if x.land)
                    pair &= fixed_lands(price,permitted,outputs,drops,indices,t)
                total |= pair
            eligible.append((slot,hits))
        return total

    return select
