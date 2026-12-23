"""Turn checks for growth, exact hand and attack conditions.

Hold the candidate card. Use the same physical library for the quiet and
opponent-spell examples. Only the self-sufficient line contributes to power.
"""
from collections import Counter
from functools import lru_cache
from random import Random
import re
from typing import NamedTuple

from . import mana_base as mana
from .counter_finish import number
from .resource_roles import rules

TRIALS = 2048
_GROW = re.compile(r"at the beginning of your upkeep, if this enchantment has (\w+) or more growth counters on it, you win the game\.")
_HAND = re.compile(r"at the beginning of your upkeep, if you have exactly (\w+) cards in your hand, you win the game\.")
_ATTACK = re.compile(r"whenever this creature attacks, you win the game if there are (\w+) or more counters on it or you have (\w+) or more cards in hand\.")
_GROWTH = "whenever one or more +1/+1 counters are put on a creature you control, put that many growth counters on this enchantment."
_PAIR = "whenever you attack with two or more creatures, put a +1/+1 counter on this creature and draw a card."
_CAST = "whenever you cast a spell, target opponent draws a card. put a +1/+1 counter on target creature."
_TYPE = re.compile(r"^at the beginning of combat on your turn, each (\w+) creature you control explores\.",re.M)
_FEES = re.compile(r"^((?:\{(?:[wubrgc]|\d+)\})+): (put a \+1/\+1 counter on target creature you control|draw a card)\.$",re.M)
_HAND_LIMIT = re.compile(r"^your maximum hand size is (\w+)\.$",re.M)


def requirement(text,win):
    if (m:=_GROW.fullmatch(win)) and _GROWTH in text:
        return "growth",number(m[1]),None
    if m:=_HAND.fullmatch(win):
        return "hand",number(m[1]),None
    if m:=_ATTACK.fullmatch(win):
        return "attack",number(m[1]),number(m[2])


class Piece(NamedTuple):
    price: tuple
    kind: str
    body: bool
    member: bool
    fee: tuple | None
    limit: int
    starter: int


def _effect(t,member):
    if _TYPE.search(t):
        return "explore"
    if _CAST in t and "if this is the second time this ability has resolved this turn, you draw two cards." in t:
        return "pair"
    if re.search(r"^whenever a player casts a spell, (?:you may )?put a \+1/\+1 counter on this creature\.",t,re.M):
        return "player"
    if "whenever an opponent casts a spell, put a +1/+1 counter on this creature" in t:
        return "opponent"
    if "whenever an opponent casts a noncreature spell, put a +1/+1 counter on this creature" in t:
        return "noncreature"
    if "whenever you draw a card, put a +1/+1 counter on this creature." in t:
        return "draw"
    if "if a creature you control would explore, instead it explores, then it explores again." in t:
        return "twice"
    if "if one or more +1/+1 counters would be put on a creature you control, twice that many +1/+1 counters" in t:
        return "double"
    if "if one or more +1/+1 counters would be put on a creature you control, that many plus one +1/+1 counters" in t:
        return "more"
    if member and f"whenever another {member} you control enters, put a +1/+1 counter on target {member} you control." in t:
        return "arrival"
    if "whenever a creature you control explores a nonland card, put a +1/+1 counter on " in t:
        return "reveal"
    if ("when this enchantment enters, any number of target opponents each draw a card." in t and
            "that creature enters with x additional +1/+1 counters on it" in t and "ingredient" in t):
        return "entry"
    if "when this creature enters, put a +1/+1 counter on target creature you control." in t:
        return "first"
    if re.search(r"^when [^,\n]+ enters, put a \+1/\+1 counter on each of up to two target creatures\.",t,re.M):
        return "two"
    if "whenever this creature attacks, double the number of +1/+1 counters on each creature you control." in t:
        return "multiply"
    if _PAIR in t:
        return "attackDraw"
    if re.search(r"^at the beginning of each player.s draw step, that player draws an additional card\.",t,re.M):
        return "extraDraw"
    if re.search(r"^\{t\}: (?:you and target opponent each draw a card\.|each player may draw a card,|draw a card\.$)",t,re.M):
        return "tapDraw"
    if re.search(r"^(?:choose an opponent\. you and that player each|you and target opponent each|"
                 r"when this (?:creature|artifact) enters, (?:target opponent draws a card and you )?) ?draw three cards\.",t,re.M):
        return "three"
    return ""


def _piece(card,member):
    line,raw,code=mana._front(card)
    t=rules(raw)
    price=mana.cost(code)
    if not price or price[0]>10 or re.search(
            r"as an additional cost|cast this spell only|cumulative upkeep|^station\b|^crew\b|isn't a creature|"
            r"skip your draw step|you can.t draw|^level |: level ",t,re.M):
        return
    body="creature" in line.split()
    enter=re.search(r"^this creature enters with (\w+) \+1/\+1 counters? on it\.",t,re.M)
    initial=(number(enter[1]) or 0) if enter else 0
    if body and not initial and str(card.get("toughness"))=="0":
        return
    kind=_effect(t,member)
    fee=None
    if m:=_FEES.search(t):
        value=mana.cost(m[1].upper())
        if value and value[0] and not kind:
            kind="add" if m[2].startswith("put") else "buy"
            fee=value
    limit=0
    if "you have no maximum hand size." in t:
        limit=100
    elif m:=_HAND_LIMIT.search(t):
        limit=number(m[1]) or 0
    if not (kind or body or limit or _GROWTH in t):
        return
    if kind=="tapDraw" and not body:
        return
    if kind in ("add","buy") and not {"enchantment","artifact","creature"}.intersection(line.split()):
        return
    if body and "defender" in t.splitlines() and not kind:
        return
    return Piece(price,kind,body,body and member in line.split(),fee,limit,initial)


@lru_cache(maxsize=32768)
def _paid(pool,price):
    return all(sum(bool(m&mask) for m in pool)>=n for mask,n in mana.requirements(price))


def _combine(a,b):
    return a[0]+b[0],tuple(sorted(a[1]+b[1]))


def _priority(piece,kind):
    role=piece.kind
    if kind=="hand":
        return {"tapDraw":6,"extraDraw":5,"three":4,"buy":3,"pair":2}.get(role,0)
    if role in ("pair","explore","multiply","entry","more","double","twice"):
        return 6
    if kind=="attack":
        return 5 if role in ("first","two","three","tapDraw","extraDraw") else 2 if piece.body else 0
    return 5 if role in ("player","draw","arrival","reveal","two","first") else 4 if piece.member else 2 if role else 1


def measure(cards,oid,check):
    kind,need,hand=check
    record=dict(kind=kind,needed=need,sources=[],coverage=0.,supported=False)
    if hand:
        record["hand"]=hand
    slots=tuple(sorted(c["oracleId"] for c in cards if c["role"]=="main" for _ in range(c["quantity"])))
    if not need or (kind=="attack" and not hand) or len(slots) not in (98,99) or slots.count(oid)!=1:
        return record
    try:
        index={}
        mana._inputs(cards,land_index=index)
        # Unsupported land modes can still be revealed by explore.
        lands={k:l for k,l in index.items() if not l.back_face}
        leaders=tuple(sorted(c["oracleId"] for c in cards if c["role"] in ("commander","partner")))
        matches={m[1] for c in cards if (m:=_TYPE.search(rules(mana._front(c)[1])))}
        member=next(iter(matches)) if len(matches)==1 else ""
        pieces={c["oracleId"]:p for c in cards if c["oracleId"] not in index and (p:=_piece(c,member))}
        if not member:
            pieces={k:p for k,p in pieces.items() if p.kind!="explore"}
        if oid not in pieces:
            return record
        stats=_trials(oid,check,slots,leaders,tuple(sorted(lands.items())),tuple(sorted(pieces.items())))
    except (KeyError,TypeError,ValueError,IndexError,AttributeError,ArithmeticError):
        return record
    turns,busy,held,hand_only,counters_only,both,helpers=stats
    record.update(supported=bool(turns[-1]),sources=list(helpers),trials=TRIALS,
                  bySeven=turns[0],byEight=turns[1],byNine=turns[2],byTen=turns[3],
                  coverage=sum(turns)/4,cast=held)
    if kind=="growth":
        record["withSpells"]=busy
    elif kind=="attack":
        record.update(handOnly=hand_only,countersOnly=counters_only,both=both)
    return record


_open = mana.mana_lands.ready_on_entry


@lru_cache(maxsize=64)
def _trials(oid,check,slots,leaders,land_rows,piece_rows):
    kind,need,hand_goal=check
    growth=kind=="growth"
    exact=kind=="hand"
    pieces=dict(piece_rows)
    lands=dict(land_rows)
    sources={k:l for k,l in land_rows if l.mana and not (l.restrict or l.search or l.fixed_choice or
                                                        l.entry=="bounce" or l.minimum_lands)}
    priority={k:_priority(p,kind) for k,p in piece_rows}
    lib=list(slots)
    lib.remove(oid)
    rng=Random(418742)
    hits=[0]*4
    busy=cast=hand_only=counters_only=both=0
    helpers=set()

    for _ in range(TRIALS):
        pile=lib.copy()
        rng.shuffle(pile)
        hand=[oid]+[pile.pop() for _ in range(6)]
        zone=list(leaders)
        field=[]
        pool=()
        state=Counter()
        limit=7
        bodies=members=points=other=on_card=0
        deployed=0
        used=set()
        active={}
        abilities={}
        # Count positive counter placements only after the win card resolves.
        # Keep opposing spells in a separate, unscored example.
        def add(n=1,events=1,target=False):
            nonlocal points,on_card
            if not deployed or not n or not events:
                return
            value=(n+state["more"])*(2**state["double"])*events
            if growth:
                points+=value
            if target:
                on_card+=value

        def draw(n):
            for _ in range(min(n,len(pile))):
                hand.append(pile.pop())
                add(events=state["draw"])

        for turn in range(1,11):
            # An intervening upkeep condition must already hold before drawing.
            if growth and deployed and points+other>=need and "busy" not in state:
                busy+=1
                state["busy"]=1
            if deployed and ((exact and len(hand)==need) or (growth and points>=need)):
                break
            if turn==10 and kind!="attack":
                turn=11
                break
            draw(1+state["extraDraw"])
            if exact and deployed and len(hand)==need:
                continue
            available=pool
            key=max((k for k in hand if k in sources),key=lambda k:sources[k].mana.bit_count(),default=None)
            if key:
                hand.remove(key)
                land=sources[key]
                ready=_open(land,field,turn)
                field.append(land)
                pool=tuple(sorted((*pool,land.mana)))
                if ready:
                    available=pool
            spent=(0,())
            triggers=0
            # Reserve all costs against one pool. Allow a second cast
            # and resolve cast triggers before its permanent can enter.
            for _ in range(2):
                if exact and deployed and len(hand)==need:
                    break
                options=[k for k in hand+zone if k in pieces and (k==oid or priority[k])
                         and _paid(available,_combine(spent,pieces[k].price))]
                if not options:
                    break
                k=max(options,key=lambda k:(k==oid,priority[k],k in zone,-pieces[k].price[0]))
                p=pieces[k]
                if k in zone:
                    zone.remove(k)
                else:
                    hand.remove(k)
                spent=_combine(spent,p.price)
                add(events=state["player"])
                if state["pair"]:
                    add(events=state["pair"],target=True)
                    triggers+=1
                    if triggers==2:
                        draw(2*state["pair"])
                if k==oid:
                    deployed=turn
                    cast+=1
                elif p.kind or p.member:
                    used.add(k)
                if p.limit:
                    limit=max(limit,p.limit)
                if p.body:
                    bodies+=1
                    active[k]=turn
                    add(p.starter+4*state["entry"],target=k==oid)
                    if p.member:
                        members+=1
                        add(events=state["arrival"])
                    if p.kind in ("first","two"):
                        add(target=True)
                        if p.kind=="two" and bodies>1:
                            add()
                state[p.kind]+=1
                if p.kind=="three":
                    draw(3)
                if p.fee:
                    abilities[p.kind]=p.fee
            # Use remaining mana for one repeatable action, with all
            # previous pips and every activation still reserved.
            action="buy" if exact else "add"
            if deployed and action in abilities and (exact or bodies):
                while not exact or len(hand)<need:
                    nxt=_combine(spent,abilities[action])
                    if not _paid(available,nxt):
                        break
                    spent=nxt
                    if exact:
                        draw(1)
                    else:
                        add(target=True)

            # Explore one creature at a time. A land leaves the library.
            # A nonland may stay on top for subsequent explores.
            if state["explore"]:
                for _ in range(state["explore"]*members*(1+state["twice"])):
                    if not pile:
                        break
                    if pile[-1] in lands:
                        hand.append(pile.pop())
                    else:
                        add(events=1+state["reveal"])
            ready=[k for k,t in active.items() if t<turn]
            # Attack with a pair first if useful. Reserve those bodies
            # before tapping any other creature for its draw ability.
            attackers=set()
            if deployed and kind=="attack" and deployed<turn:
                attackers.add(oid)
            if len(ready)>=2 and state["attackDraw"] and not (exact and len(hand)>=need):
                for k in sorted(ready,key=lambda k:pieces[k].kind=="tapDraw"):
                    if len(attackers)>=2:
                        break
                    attackers.add(k)
                add(events=state["attackDraw"],target=kind=="attack" and pieces[oid].kind=="attackDraw")
                draw(state["attackDraw"])
            # In an uncontested combat, an attack can double existing
            # counters. Ignore counters placed before the goal was cast.
            for k in ready:
                if pieces[k].kind=="multiply":
                    add(points if growth else on_card,target=kind=="attack")
                    other*=1+2**state["double"]
                    attackers.add(k)
            if oid in attackers and kind=="attack":
                enough=on_card>=need
                full=len(hand)>=hand_goal
                if enough or full:
                    hand_only+=int(full and not enough)
                    counters_only+=int(enough and not full)
                    both+=int(enough and full)
                    break
            for k in ready:
                if k not in attackers and pieces[k].kind=="tapDraw" and not (exact and len(hand)>=need):
                    draw(1)
            while len(hand)>limit:
                hand.remove(min(hand,key=lambda k:(k==oid,priority.get(k,0),k in sources)))
            if deployed and growth:
                # Counterfactual circuit with three opposing spells,
                # two of them noncreatures. Never added to the score.
                extra=3*(state["opponent"]+state["player"])+2*state["noncreature"]
                other+=extra*(1+state["more"])*(2**state["double"])
        else:
            turn=11
        if turn<=10:
            for i in range(max(0,turn-7),4):
                hits[i]+=1
            helpers.update(used)
    return (tuple(x/TRIALS for x in hits),busy/TRIALS,cast/TRIALS,hand_only/TRIALS,
            counters_only/TRIALS,both/TRIALS,tuple(sorted(helpers)))


def explore(cards,leader):
    """Use natural draws, separate from holding an alternate-win spell."""
    match=_TYPE.search(rules(mana._front(leader)[1]))
    if not match:
        return
    member=match[1]
    key=leader["oracleId"]
    slots=tuple(sorted(c["oracleId"] for c in cards if c["role"]=="main" for _ in range(c["quantity"])))
    if len(slots) not in (98,99):
        return
    index={}
    mana._inputs(cards,land_index=index)
    lands=tuple(sorted((k,l) for k,l in index.items() if not l.back_face))
    pieces={c["oracleId"]:p for c in cards if c["oracleId"] not in index and
            (p:=_piece(c,member)) and (p.member or p.kind=="twice" or c["oracleId"]==key)}
    if key not in pieces:
        return
    active,hits,extra,units,attackers=_explore(slots,key,lands,tuple(sorted(pieces.items())))
    return dict(kind="explore",subtype=member.title(),turn=7,trials=TRIALS,active=active,
                hit=hits,cards=extra,explorations=units,attackers=dict(attackers),
                slots=sum(k in pieces and pieces[k].member for k in slots))


@lru_cache(maxsize=64)
def _explore(slots,key,land_rows,piece_rows):
    pieces=dict(piece_rows)
    lands=dict(land_rows)
    sources={k:l for k,l in land_rows if l.mana and not (l.restrict or l.search or l.fixed_choice or
                                                        l.entry=="bounce" or l.minimum_lands)}
    rng=Random(712094)
    active=hit=extra=events=0
    attackers=Counter()
    for _ in range(TRIALS):
        pile=list(slots)
        rng.shuffle(pile)
        hand=[pile.pop() for _ in range(7)]
        field=[]
        pool=()
        commander=False
        twice=False
        team=[]
        grown=set()
        for turn in range(1,8):
            hand.append(pile.pop())
            available=pool
            k=max((k for k in hand if k in sources),key=lambda k:sources[k].mana.bit_count(),default=None)
            if k:
                hand.remove(k)
                land=sources[k]
                ready=_open(land,field,turn)
                field.append(land)
                pool=tuple(sorted((*pool,land.mana)))
                if ready:
                    available=pool
            spent=(0,())
            for _ in range(2):
                choices=[k for k in hand+([] if commander else [key]) if k in pieces and
                         _paid(available,_combine(spent,pieces[k].price))]
                if not choices:
                    break
                k=max(choices,key=lambda k:(k==key,pieces[k].kind=="twice" and bool(team),-pieces[k].price[0]))
                if k==key:
                    commander=True
                else:
                    hand.remove(k)
                p=pieces[k]
                spent=_combine(spent,p.price)
                if p.member:
                    team.append((k,turn))
                if p.kind=="twice":
                    twice=True
            if commander:
                # Resolve the older creatures last so a land is less
                # likely to take a counter away from a ready attacker.
                for i in reversed(range(len(team))):
                    for _ in range(1+int(twice)):
                        if not pile:
                            break
                        events+=1
                        if pile[-1] in lands:
                            hand.append(pile.pop())
                            extra+=1
                        else:
                            grown.add(i)
            while len(hand)>7:
                hand.remove(min(hand,key=lambda k:(k in pieces,k in sources)))
        eligible=[team[i][0] for i in grown if team[i][1]<7]
        active+=int(commander)
        hit+=bool(eligible)
        attackers.update(eligible)
    return (active/TRIALS,hit/TRIALS,extra/TRIALS,events/TRIALS,
            tuple(sorted((k,n/TRIALS) for k,n in attackers.items())))
