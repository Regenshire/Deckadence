"""Delayed charge wins. Hold the payoff, then play one land and at most
one spell per turn. Count the actual turns on which a threshold is reached.
"""
from functools import lru_cache
from random import Random
import re

from . import mana_base as mana
from .resource_roles import rules

_NUMBERS = dict(zip("a one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen twenty".split(), [1,*range(1,21)]))


def number(word):
    return int(word) if word.isdecimal() and len(word)<=3 else _NUMBERS.get(word)


_CLOCK = re.compile(r"^when this artifact has (\w+) or more charge counters on it, you win the game\.$")
_STEP = re.compile(r"^at the beginning of your upkeep, (?:you may )?put a charge counter on this artifact\.$",re.M)
_DIRECT = re.compile(r"^\{t\}: put (\w+) charge counters? on target artifact\.$",re.M)
_SPEND = re.compile(r"^sacrifice this (?:artifact|creature): put (\w+) charge counters? on target artifact\.$",re.M)
_COMBAT = re.compile(r"^(?:(\d+)\+ \| )?at the beginning of combat on your turn, put "
                     r"(?:your choice of a \+1/\+1 counter or )?(\w+) charge counters? on "
                     r"(?:up to one )?(?:other )?target artifact\.$",re.M)


def threshold(text,win):
    rule=_CLOCK.fullmatch(win)
    if rule and _STEP.search(text):
        return number(rule[1])


def _source(card):
    line,text,code=mana._front(card)
    text=rules(text)
    # Require the printed colored payment for Phyrexian symbols.
    price=mana.cost(code.replace("/P}","}"))
    if not price or price[0]>10 or re.search(
            r"additional cost|cast this spell only|as an additional|cumulative upkeep|enters tapped",text):
        return None
    creature="creature" in line.split()
    body=creature and str(card.get("power") or "").isdigit() and int(card["power"])>0
    if creature and re.search(r"^station\b|^crew\b|isn't a creature|is not a creature",text,re.M):
        return None
    for regex,kind in ((_DIRECT,"tap"),(_COMBAT,"combat")):
        if m:=regex.search(text):
            n=number(m[m.lastindex])
            if not n or (kind=="combat" and m[1] and (m[1]!="1" or not re.search(r"^station\b",text,re.M))):
                continue
            station=kind=="combat" and bool(m[1])
            sacrifice=_SPEND.search(text)
            return ("station" if station else kind,mana.requirements(price),n,
                    number(sacrifice[1]) if sacrifice else 0,creature and "haste" not in text.splitlines())
    # A spell proliferating once and a tapped trigger are distinct. Never
    # assume a creature connects, an opponent acts, or a counter already exists.
    if ({"instant","sorcery"} & set(line.split()) and re.search(r"(?:^|\. |, then )proliferate\.$",text,re.M)):
        return ("once",mana.requirements(price),1,0,False)
    if re.search(r"^when this (?:creature|artifact) enters, double the number of each kind of counter "
                 r"on any number of target permanents\.$",text,re.M):
        return ("double",mana.requirements(price),0,0,False)
    if body:
        tap=bool(re.search(r"^whenever [^,\n]+ becomes tapped, proliferate\.$",text,re.M))
        return ("pilot",mana.requirements(price),int(tap),0,False)


def _land_cost(c):
    text=rules(mana._front(c)[1])
    m=re.search(r"^\{(\d+)\}, \{t\}: proliferate\.$",text,re.M)
    return int(m[1]) if m else None


def measure(cards,key,needed):
    """Only the direct charge path is sampled. Other plans keep their own roles."""
    note=dict(kind="charge",needed=needed,sources=[],supported=False,coverage=0.)
    target=next(c for c in cards if c["oracleId"]==key)
    price=mana.cost(mana._front(target)[2])
    if not price or target["role"]!="main":
        return note
    note["alone"]=max(price[0],1)+needed
    slots=tuple(sorted(c["oracleId"] for c in cards if c["role"]=="main" for _ in range(c["quantity"])))
    if len(slots) not in (98,99) or slots.count(key)!=1:
        return note
    lands={}
    mana._inputs(cards,land_index=lands)
    # Count one unrestricted unit per land. Skip exchanges and optional
    # modes that cannot be represented by one persistent color mask.
    lands={k:v for k,v in lands.items() if v.mana and not (v.back_face or v.restrict or v.search or
           v.fixed_choice or v.entry=="bounce" or v.minimum_lands)}
    abilities={c["oracleId"]:n for c in cards if c["oracleId"] in lands and (n:=_land_cost(c)) is not None}
    helpers={c["oracleId"]:h for c in cards if c["oracleId"]!=key and "land" not in mana._front(c)[0].split()
             and (h:=_source(c))}
    leaders=tuple(sorted(c["oracleId"] for c in cards if c["role"]!="main" and c["oracleId"] in helpers))
    sources=sorted(set(abilities)|{k for k,h in helpers.items() if h[0]!="pilot" or h[2] and any(
        e[0]=="station" for e in helpers.values())})
    note.update(sources=sources,trials=mana.TRIALS)
    clock=mana.requirements(price)
    reached,cast,stationed=_trials(slots,key,needed,clock,leaders,tuple(sorted(lands.items())),
                                    tuple(sorted(helpers.items())),tuple(sorted(abilities.items())))
    note.update(supported=bool(reached[-1]),bySeven=reached[0],byEight=reached[1],byNine=reached[2],byTen=reached[3],
                coverage=sum(reached)/4,cast=cast,stationed=stationed)
    return note


@lru_cache(maxsize=128)
def _trials(slots,key,needed,clock,leaders,land_rows,support_rows,ability_rows):
    abilities=dict(ability_rows)
    lands=dict(land_rows)
    helpers=dict(support_rows)
    library=list(slots)
    library.remove(key)
    rng=Random(537913)
    hits=[0]*4
    cast=stationed=0
    for _ in range(mana.TRIALS):
        pile=rng.sample(library,16)
        pool=[]
        field=[]
        hand=[]
        choices=list(leaders)
        land_fee=None
        running=pilot=active=False
        ordinary=False
        counters=prolif=each=end=0
        station=0
        for turn in range(1,11):
            # The first upkeep following the cast adds the first counter.
            if running:
                counters+=1
            for k in pile[:7] if turn==1 else (pile[turn+5],):
                if k in lands:
                    hand.append((lands[k],abilities.get(k)))
                elif k in helpers:
                    choices.append(k)
            available=pool
            if hand:
                # Establish fixing early. An uncertain entry waits a turn.
                land,fee=max(hand,key=lambda pair:pair[0].mana.bit_count())
                hand.remove((land,fee))
                ready=mana.mana_lands.ready_on_entry(land,field,turn)
                field.append(land)
                pool=pool+[land.mana]
                if ready:
                    available=pool
                if fee is not None:
                    land_fee=fee if land_fee is None else min(fee,land_fee)
            def paid(tests):
                return all(sum(bool(m&mask) for m in available)>=n for mask,n in tests)

            # Deploy the clock as soon as possible. One cast, then combat,
            # then optional one-shot effects. Hold doubling for a finish.
            late=after=0
            if not running and paid(clock):
                running=True
                cast+=1
            else:
                pick=None
                best=0
                for k in choices:
                    kind,tests,n,sac,sick=helpers[k]
                    if kind=="station" and station:
                        continue
                    if kind=="pilot" and pilot and not n:
                        continue
                    if kind in ("once","double") and not running:
                        continue
                    extra=each+(station+prolif if pilot and station else 0)
                    if kind=="double" and 2*(counters+extra+end)<needed:
                        continue
                    weight={"station":5,"combat":5,"tap":4,"pilot":3 if n else 2,"once":1,"double":6}[kind]
                    if weight>best and paid(tests):
                        best=weight
                        pick=k
                # Reserve both the land tap and its activation. Never use
                # an entering tapped source or spend the same mana twice.
                if (pick is None and running and land_fee is not None
                        and available is pool and len(pool)>land_fee):
                    after=1
                if pick is not None:
                    choices.remove(pick)
                    kind,_,n,sac,sick=helpers[pick]
                    if kind=="station":
                        station=n
                    elif kind=="pilot":
                        pilot=True
                        ordinary|=not n
                        prolif+=n
                    elif kind=="once":
                        after=1
                    elif kind=="double":
                        after=2
                    else:
                        each+=n
                        end+=sac or 0
                        late=n if sick else 0
            unlock=pilot and station and not active
            if unlock:
                active=True
                stationed+=1
            if running:
                # Station can tap a newly cast creature. After combat a
                # second pilot can tap, but the first had to unlock combat.
                counters+=each-late
                if active:
                    miss=int(unlock and not ordinary and not counters)
                    counters+=station+prolif-miss
                # Sacrifice only when it finishes. No future tap credit.
                total=counters+end
                if total and after:
                    total=total*2 if after==2 else total+1
                if counters and after:
                    counters=counters*2 if after==2 else counters+1
                if total>=needed:
                    for i in range(max(0,turn-7),4):
                        hits[i]+=1
                    break
    return tuple(x/mana.TRIALS for x in hits),cast/mana.TRIALS,stationed/mana.TRIALS
