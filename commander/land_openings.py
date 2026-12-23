"""Natural land drops and usable mana at the start of multiplayer games.

Replay the same deals that pay the printed costs. A first-turn land may
enter tapped. Thereafter require one new usable source on each turn. No
extra draws, ramp spells, life limits or land recursion in this check.
"""
from collections import defaultdict

from . import discount_lands, mana_lands as ml, scaling_curve


class ConditionalSources:
    """Prove one conditional drop on the actual land sequence.

    Keep each earlier turn's payable costs separate. One witness suffices
    for a source. Once a deal uses one, it cannot use another and silently
    spend the same creature or spell twice. This is a conservative test.
    """
    def __init__(self,lands,hands,slots):
        self.hands = hands
        self.used = self.creatures = self.enchantments = 0
        self.sources = [i for i,v in enumerate(lands) if conditional(v)]
        self.cards = []
        for pos,card,price,line in slots:
            artifact = "artifact" in line.split()
            body = scaling_curve._play(pos,card,price,line,lambda _:0)
            if not body and not artifact:
                continue
            if "aura" in line.split() and (not body or body.target!="land"):
                continue
            if "saga" in line.split():
                # The final chapter can force sacrifice before the source.
                continue
            self.cards.append((pos,price,artifact,body))
        self.previous = []
        self.pay = discount_lands._payer([])
        self.history = []

    def record(self,land,deals,live):
        # The helper needs one paid cast, so pathways can choose either
        # face for that one payment. Filters provide only net generic here.
        if not conditional(land):
            mana = land.mana or ml.GENERIC
            self.now[mana] |= live
            self.later[mana] |= deals
            if land.creature:
                self.creatures |= deals
            if land.enchantment:
                self.enchantments |= deals

    def begin(self):
        self.now = defaultdict(int)
        self.later = defaultdict(int)

    def complete(self,turn):
        self.history.append((turn,discount_lands._payer(self.previous+[self.now])))
        self.previous.append(self.later)
        self.pay = discount_lands._payer(self.previous)

    def available(self,land,turn,possible):
        valid = 0
        if land.creature_output:
            valid = self.creatures
        elif land.enchantment_output:
            valid = self.enchantments
        for pos,price,artifact,body in self.cards:
            if not possible & ~valid:
                break
            if land.restrict:
                # A Workshop tap must actually pay for part of this cast.
                # Assign explicit colorless pips first, then generic mana.
                if not artifact:
                    continue
                cost = artifact_remainder(price,land.amount)
                if cost is not None:
                    present = ml.FULL if pos<0 else self.hands[turn][pos]
                    valid |= present & self.pay(cost)
            elif body and (body.bodies if land.creature_output else body.enchantments):
                if not price[0] and not body.target:
                    valid |= ml.FULL if pos<0 else self.hands[turn][pos]
                for t,pay in self.history:
                    present = ml.FULL if pos<0 else self.hands[t][pos]
                    valid |= present & pay(price)
        return possible & valid


def conditional(v):
    return bool(v.creature_output or v.enchantment_output or
                (not v.mana and v.restrict=="artifact" and v.amount>1))


def artifact_remainder(price,amount):
    value,pips = price
    colored = tuple(p for p in pips if not p & ml.mask("C"))
    units = min(amount,value-len(colored))
    if not units:
        return None
    # A hybrid symbol permitting colorless is spent after mandatory {C}.
    choices = sorted((p for p in pips if p & ml.mask("C")),key=int.bit_count)
    return value-units,tuple(sorted(colored+tuple(choices[units:])))


def openings(lands,hands,slots=()):
    size=len(lands)
    if not size:
        return None
    # Fixed, type-based sequencing. Start with a slow land where possible
    # and make the later drops with short entry windows before open lands.
    def priority(i,first):
        v=lands[i]
        slow=(v.entry in ("slow","typed","basics","reveal","tapped") or
              v.creature or v.fetched_tapped or v.mana==ml.GENERIC)
        # Types on the first land can unlock later check lands. Among
        # those choices, spend a forced tapped entry while the turn is free.
        # Later, use fast lands first and reveal before playing the card
        # that could be shown. Neither choice looks at later draws.
        if first:
            order=(not slow,not bool(v.types),v.entry!="tapped" and not v.fetched_tapped)
        else:
            order=(v.entry not in ("fast","firstThree"),v.entry!="reveal",not bool(v.types))
        return (*order,"basic" not in v.types,not v.search,len(options.get(i,())),i)
    options={i:tuple(sorted(ml.targets(lands,v.search),
                           key=lambda j:(lands[j].entry!="open", -len(lands[j].types),j)))
             for i,v in enumerate(lands) if v.search}
    first=sorted(range(size),key=lambda i:priority(i,True))
    rest=sorted(range(size),key=lambda i:priority(i,False))
    # A dual requiring two basics can wait if both normal basic drops
    # are already available. The guaranteed untapped basics remain legal
    # choices even if there is no other tapped land in hand.
    pair=0
    if any(v.entry=="basics" for v in lands):
        pair=ml.counts((hands[1][i] for i,v in enumerate(lands)
                        if "basic" in v.types and v.entry=="open" and v.mana and not v.creature),2)[2]
    spent=[0]*size
    controlled={k:0 for k in ml.BASIC}
    basics=two_basics=0
    active=ml.FULL
    support=ConditionalSources(lands,hands,slots) if slots and any(map(conditional,lands)) else None
    rows=[]
    for turn in range(1,5):
        seen=hands[turn][:size]
        draw=ml.counts(seen,turn)[turn]
        waiting=active & draw
        chosen=0
        if support:
            support.begin()
        def play(j,mask,immediate=True):
            nonlocal basics,two_basics,chosen,waiting
            if mask:
                if support:
                    land=lands[j]
                    live=immediate and (turn>1 or (land.entry in ("open","fast","firstThree") and not land.creature
                                                   and land.mana!=ml.GENERIC))
                    support.record(land,mask,mask if live else 0)
                for k in lands[j].types:
                    if k=="basic":
                        two_basics |= basics & mask
                        basics |= mask
                    elif k in controlled:
                        controlled[k] |= mask
                spent[j] |= mask
                chosen |= mask
                waiting &= ~mask
        for i in first if turn==1 else rest:
            if not waiting:
                break
            v=lands[i]
            can=waiting & seen[i] & ~spent[i]
            if not can or v.entry=="bounce":
                continue
            if turn==1 and v.entry=="basics":
                can &= ~pair
            if turn>1:
                if (v.creature or v.entry=="tapped" or (v.entry=="slow" and turn<3)
                        or (v.entry in ("fast","firstThree") and turn>3)):
                    continue
                if v.entry=="basics":
                    can &= two_basics
                elif v.entry=="typed":
                    can &= ml._union(controlled.get(k,0) for k in v.check)
                elif v.entry=="reveal":
                    can &= ml._union(seen[j] & ~spent[j] for j,w in enumerate(lands)
                                  if j!=i and not w.back_face and set(w.types).intersection(v.check))
            if not can:
                continue
            if v.mana:
                play(i,can)
            elif v.search:
                delayed = turn==1 and v.entry=="tapped" and not v.fetched_tapped
                if (v.entry!="open" and not delayed) or (turn>1 and v.fetched_tapped and not (v.passage and turn>=4)):
                    continue
                # A search consumes its own slot and one legal target.
                # Reserve the four-turn draw order. Never replay a target
                # as a future draw or let two fetches take the same card.
                for j in options[i]:
                    target=lands[j]
                    if (turn>1 or delayed) and (target.entry!="open" or target.creature):
                        continue
                    take=can & waiting & ~spent[j] & ~hands[4][j]
                    if take:
                        spent[i] |= take
                        play(j,take,not delayed and not v.fetched_tapped)
                        if not can & waiting:
                            break
            elif turn>1 and v.convert and v.convert[0]==ml.ANY:
                # A pair for one generic mana nets one usable mana.
                play(i,can)
        if support:
            # Prefer independent land drops. Only rescue a deal after
            # all ordinary ways of continuing the sequence have failed.
            for i in support.sources:
                possible=waiting & seen[i] & ~spent[i] & ~support.used
                if possible and lands[i].entry=="open":
                    valid=support.available(lands[i],turn,possible)
                    support.used |= valid
                    play(i,valid)
            support.complete(turn)
        active=chosen
        if turn>1:
            rows.append(dict(turn=turn,draw=draw.bit_count()/ml.TRIALS,
                             ready=active.bit_count()/ml.TRIALS))
            if support:
                rows[-1]["conditional"]=(active & support.used).bit_count()/ml.TRIALS
    # Isolate entry and source quality from raw land density. Actual costs
    # already include the chance of having enough mana from all sources.
    total=sum(r["draw"] for r in rows)
    return dict(turns=rows, reliability=sum(r["ready"] for r in rows)/total if total else 0.)
