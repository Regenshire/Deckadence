"""One consistent sequence of natural land drops for commander discounts.

Each bit represents one of mana_base's kept deals. Choose a land only once
per turn in a deal, preserve fixed color choices and the fetched permanent,
and reuse that same board for both prices on the following turn.
"""
from collections import defaultdict
from functools import lru_cache

from . import mana_base as mb, mana_lands as ml


def _by_color(boards, color):
    """One bitset per land drop. A multicolor source still supplies one pip."""
    for row in boards:
        mask = 0
        for mana, deals in row.items():
            if color & mana:
                mask |= deals
        yield mask


def _payer(boards):
    @lru_cache(None)
    def sources(color):
        return ml.counts(_by_color(boards, color), len(boards))

    @lru_cache(None)
    def payment(price):
        if price[0] > len(boards):
            return 0
        ok = ml.FULL
        for color, n in mb.requirements(price):
            if n:
                ok &= sources(color)[n]
        return ok
    return payment


def sequence(lands, hands, price, line, *, history=None, through_last=False):
    """Play toward the commander's printed pips, then prefer flexible sources.

    No rocks, floating mana, opponent colors, pregame acceleration, filter
    chains or bounce-land replay. Reserve fetched cards outside these draws
    to avoid counting a selected land as a later draw too.
    """
    deadline, pips = price
    # A full history through turn seven has no draws beyond the horizon.
    reserve = deadline+1 if history is None or through_last else deadline+3
    choices = []
    for i, land in enumerate(lands):
        if land.search:
            for j in ml.targets(lands, land.search):
                choices.append((i, j))
        if land.mana or land.accepts(line):
            choices.append((i, i))
    used = [0]*len(lands)
    played = [0]*len(lands)
    leader, later = [], []

    for turn in range(1, deadline+2):
        before = turn < deadline or (through_last and turn==deadline)
        last = turn > deadline
        options = []
        for i,j in choices:
            land = lands[j]
            if land.entry=="bounce" or (i!=j and lands[i].entry!="open"
                                        and (land.entry!="open" or lands[i].fetched_tapped)):
                # A tapped fetch has to wait until the next turn to search.
                # Only take that route with an immediately usable target.
                continue
            active = hands[turn][i] & ~used[i]
            if i != j:
                active &= ~used[j] & ~hands[reserve][j]
            if not active:
                continue
            ready = active
            if not before or history is not None:
                if (land.creature or land.entry=="tapped" or
                        (i!=j and lands[i].entry!="open") or
                        (i!=j and lands[i].fetched_tapped and not (lands[i].passage and turn>=4))):
                    active = 0
                if land.entry in ("fast","firstThree") and turn>3:
                    active = 0
                if land.entry=="slow" and turn<3:
                    active = 0
                if land.entry=="typed":
                    active &= ml.counts((played[z] for z,x in enumerate(lands)
                                         if set(x.types).intersection(land.check)),1)[1]
                elif land.entry=="basics":
                    active &= ml.counts((played[z] for z,x in enumerate(lands) if 'basic' in x.types),2)[2]
                elif land.entry=="reveal":
                    active &= ml.counts((hands[turn][z] & ~used[z] for z,x in enumerate(lands)
                                         if z!=i and not x.back_face and set(x.types).intersection(land.check)),1)[1]
                if land.mana==ml.GENERIC and turn==1:
                    active = 0
                if before:
                    ready,active = active,ready
                else:
                    ready = active
                if not active:
                    continue
            if not active:
                continue
            # A pathway chooses its face once. A legendary-only colored
            # mode may help cast the commander but is never generic fixing.
            outputs = [land.mana]
            if land.fixed_choice:
                outputs = [1<<b for b in range(6) if land.mana & (1<<b)]
            for output in outputs:
                base = output | (land.extra if not last and land.accepts(line) else 0)
                if base:
                    early_tap = before and (land.entry not in ("open","fast","firstThree") or land.creature or lands[i].fetched_tapped)
                    rank = (bool(output), output.bit_count(), bool(early_tap), i==j)
                    options.append((rank,i,j,base,output,active,ready))
        options.sort(key=lambda v:v[0], reverse=True)
        # Fill an unmet colored requirement before taking an off-color land.
        required = {}
        if not last:
            for color in set(pips):
                slots = pips.count(color)
                required[color] = ml.FULL ^ ml.counts(_by_color(leader,color),slots)[slots]
        front, back = defaultdict(int), defaultdict(int)
        now = defaultdict(int)
        available = ml.FULL
        for colored in (True, False):
            for _, i,j,base,output,active,ready in options:
                take = active & available
                if not take:
                    continue
                if colored:
                    needed = 0
                    for color, missing in required.items():
                        if color & base:
                            needed |= missing
                    take &= needed
                if take:
                    used[i] |= take
                    used[j] |= take
                    played[j] |= take
                    front[base] |= take
                    back[output] |= take
                    if history is not None:
                        now[output] |= take & ready
                    available &= ~take
        if not last:
            leader.append(front)
        if history is not None:
            history.append((_payer(later+[now]),tuple(used)))
        later.append(back)
    return _payer(leader)(price), _payer(later)
