"""Can an artifact search loop actually start on the deals in finish_pace?

Payment for a library search competes with using the same tokens as mana.
Bank the tokens. Count the tap sequence before attacks or the final outlet.
"""
from collections import defaultdict
from functools import lru_cache
import re
from typing import NamedTuple

from . import evoke_support as paid, library_entry, mana_base as mb, trigger_clock as clock


class Spell(NamedTuple):
    price: tuple
    line: str
    member: bool = False
    power: int = 0
    crew: int = 0
    action: str = ""


_TRIGGER = re.compile(r"(?m)^whenever an? (\w+) you control becomes tapped, create a treasure token\.$")
_SEARCH = re.compile(r"(?m)^sacrifice five treasures: search your library for an artifact(?: or \w+)? card, "
                     r"put (?:that card|it) onto the battlefield(?:, then shuffle)?\.$")
_UNTAP = "tap two untapped artifacts you control: untap target artifact."
_DOUBLER = ("if a triggered ability of another creature you control of the chosen type triggers, "
            "it triggers an additional time.")
_RESERVED = paid.Source(mb.mask("C"),restrict="tap helper")


def _leader(card):
    line,text,raw=mb._front(card)
    match=_TRIGGER.search(text)
    if (not match or not _SEARCH.search(text) or "creature" not in line.split()
            or match[1] not in line.split() or "as an additional cost" in text):
        return
    price=mb.cost(raw)
    power=str(card.get("power") or "")
    if not price or not power.isdecimal() or "{X}" in raw:
        return
    # A lord can increase the crew power of other members, never itself.
    plural=match[1][:-1]+"ves" if match[1].endswith("f") else match[1]+"s"
    bonus=int(f"other {plural} you control get +1/+0." in text)
    return match[1],bonus,Spell(price,line,True,int(power))


def _spell(card,tribe):
    line,text,raw=mb._front(card)
    types=set(line.split())
    if ("land" in types or not types.intersection(("creature","artifact")) or
            re.search(r"as an additional cost|cast this spell only|enters tapped|"
                      r"enters the battlefield tapped|unless you sacrifice",text)):
        return
    creature="creature" in types
    artifact="artifact" in types
    chosen=(creature and "as this creature enters, choose a creature type." in text and
            "this creature is the chosen type in addition to its other types." in text)
    # A kindred artifact may have changeling. Creating a token with
    # changeling does not give the Equipment itself that ability.
    member=bool(tribe in types or chosen or re.search(r"(?m)^changeling\b",text))
    crew=re.search(r"(?m)^crew (\d+)(?: \(|$)",text) if "vehicle" in types else None
    role=""
    if artifact and text==_UNTAP:
        role="untap"
    elif artifact and not creature and "{t}, tap an untapped creature you control: add one mana of any color." in text:
        role="drum"
    elif f"tap an untapped {tribe} you control: target creature gets +2/+0 until end of turn." in text:
        role="tap"
    elif chosen and _DOUBLER in text:
        role="double"
    elif artifact and not creature and text=="{t}: add {c}{c}.":
        role="rock"
    elif member and not creature and "{t}: add one mana of any color." in text:
        role="self"
    elif crew and "each equal to the number of cards exiled" in text:
        role="fragile"
    if not (role or member or crew):
        return
    if "{X}" in raw:
        if not crew or not str(card.get("power") or "").isdecimal():
            return
        raw=raw.replace("{X}","{0}")
    price=mb.cost(raw)
    power=str(card.get("power") or "")
    if not price or creature and member and not power.isdecimal():
        return
    return Spell(price,line,member,int(power) if creature and member else 0,
                 int(crew[1]) if crew else 0,role)


def _searches(board,tapped,pile,balance,engine,targets):
    """Reserve five distinct Treasures for each card still in the library."""
    count=0
    if engine not in board:
        if engine not in pile:
            return
        count+=1
    elif engine in tapped:
        return
    if not any(k in board and k not in tapped for k in targets):
        if not any(k in pile for k in targets):
            return
        count+=1
    if balance>=5*count:
        return count


def _taps(board,plays,head,bonus,vehicle,unused):
    """Declare the noncombat taps. A creature can pay only one tap cost."""
    members={k for k in board if plays[k].member}
    creatures={k for k in members if "creature" in plays[k].line.split()}
    tapped={k for k in members if plays[k].action=="self"}
    if any(plays[k].action=="tap" for k in board):
        tapped.update(members)
    bodies=creatures-tapped
    crew=land=False
    if vehicle and bodies and sum(plays[k].power+bonus*(k!=head) for k in bodies)>=plays[vehicle].crew:
        tapped.update(bodies)
        crew=True
    else:
        drums=sum(plays[k].action=="drum" for k in board)
        for i,k in enumerate(sorted(bodies,key=lambda k:(board[k],k),reverse=True)[:drums+unused]):
            tapped.add(k)
            land|=i>=drums
    copies=1+sum(plays[k].action=="double" for k in board)
    return tapped,len(tapped)*copies,crew,land


def _available(pool,casts,rest,held):
    """Can a spare source pay instead, keeping a tap land for its ability?

    Replay in cast order. In particular, a rock cannot pay for itself.
    Try the fewest helper lands first without changing which spells resolve.
    """
    minimum=rest.count(_RESERVED)
    for retained in range(held,minimum,-1):
        alternative=pool+(_RESERVED,)*(held-retained)
        for p in casts:
            alternative=paid.pay(alternative,p.price,p.line)
            if alternative is None:
                break
            if p.action=="rock":
                alternative+=(paid.Source(mb.mask("C")),)*2
        else:
            return retained
    return minimum


def _replay(t,head,engine,targets,plays,bonus,fading):
    board={}
    ages={}
    tokens=rocks=0
    vehicle=None
    events={}
    price=plays[head].price
    for turn in range(1,8):
        t.start(price)
        for k in tuple(t.field):
            if k in fading:
                since=ages.setdefault(k,turn)
                if since<turn and ((fading[k]=="city" and t.drops) or
                                   (fading[k]=="saga" and since+2<=turn)):
                    t.field.remove(k)
                    if k in t.ready:
                        t.ready.remove(k)
        # Prefer an ordinary colorless source when two could pay.
        # A land spent to cast a spell is unavailable as a tap outlet.
        held=sum(t.lands[k].color_cost=="tap" for k in t.ready)
        t.ready=[k for k in t.ready if t.lands[k].color_cost!="tap"]
        t.rocks=(mb.mask("C"),)*rocks
        pool=paid.field(t)
        sources=pool+(_RESERVED,)*held
        casts=[]

        def complete(tapped=()):
            if head not in board:
                return False
            count=_searches(board,tapped,t.pile,tokens,engine,targets)
            if count is None:
                return False
            events["loop"]=events[("cast","one","two")[count]]=turn
            return True

        if complete():
            break
        while True:
            options=[]
            for k in t.hand+([] if head in board else [head]):
                p=plays.get(k)
                if not p or (p.crew and vehicle):
                    continue
                if k==engine and not (targets.intersection(board) or tokens>=5):
                    continue
                rest=paid.pay(sources,p.price,p.line)
                if rest is None:
                    continue
                rank=(k==head,p.action=="rock",k==engine,k in targets and engine in board,
                      p.member,bool(p.crew),-p.price[0],k)
                options.append((rank,k,rest))
            if not options:
                break
            _,k,sources=max(options)
            if k!=head:
                t.hand.remove(k)
            board[k]=turn
            if held:
                casts.append(plays[k])
            if plays[k].action=="rock":
                rocks+=2
                sources+=(paid.Source(mb.mask("C")),)*2
            if plays[k].crew:
                vehicle=k
            if complete():
                return events
        if head in board:
            unused=_available(pool,casts,sources,held) if held else sources.count(_RESERVED)
            tapped,gain,crew,land=_taps(board,plays,head,bonus,vehicle,unused)
            tokens+=gain
            if crew:
                events.setdefault("crew",turn)
                if plays[vehicle].action=="fragile":
                    del board[vehicle]
                    vehicle=None
            if land:
                events.setdefault("land",turn)
            if tokens>=5 and (engine in t.pile or any(k in t.pile for k in targets)):
                events.setdefault("five",turn)
            if complete(tapped):
                break
        while len(t.hand)>7:
            t.hand.remove(min(t.hand,key=lambda k:(k in plays,k in t.lands)))
    return events


@lru_cache(maxsize=48)
def _run(head,engine,targets,bonus,positions,nlands,land_rows,spell_rows,temporary):
    lands,plays,fading=dict(land_rows),dict(spell_rows),dict(temporary)
    queries={q:clock.top._search(lands,q) for q in {v.search for v in lands.values() if v.search}}
    outlets={k for k,p in plays.items() if p.crew or p.action in ("drum","tap","self")}
    outlets.update(k for k,l in land_rows if l.color_cost=="tap")
    masks=defaultdict(int)
    if not outlets:
        return ()
    for i,indices in enumerate(library_entry._draws(len(positions),nlands)):
        opening=[positions[j] for j in indices]
        # A direct draw can also complete this loop without a search.
        if not queries and not any(k in outlets or k==engine or k in targets for k in opening):
            continue
        t=clock.Table(positions,lands,{},queries,31113+i)
        t.hand=opening[:7]
        t.pile=list(positions)
        for k in opening:
            t.pile.remove(k)
        if queries:
            t.rng.shuffle(t.pile)
        t.pile.extend(reversed(opening[7:]))
        seen=next((max(1,j-6) for j,k in enumerate(opening) if k in outlets),None)
        if seen:
            masks["seen",seen]|=1<<i
        for key,turn in _replay(t,head,engine,targets,plays,bonus,fading).items():
            masks[key,turn]|=1<<i
    return tuple(masks.items())


def study(cards,plans,slots,index):
    """Require a verified route, commander, repeatable search and real targets."""
    selected=[(name,groups) for name,groups in plans if name.startswith("Artifact chain with ")]
    if not selected:
        return ()
    count=sum(map(len,slots.values()))
    if count not in (98,99):
        return ()
    heads=[(c["oracleId"],spec) for c in cards if c["role"] in ("commander","partner")
           and (spec:=_leader(c))]
    if len(heads)!=1:
        return ()
    head,(tribe,bonus,leader)=heads[0]
    positions=[None]*count
    for k,indices in slots.items():
        for i in indices:
            positions[i]=k
    spells={head:leader}
    fading={}
    engines=set()
    members=set()
    for c in cards:
        if c["role"]!="main":
            continue
        k=c["oracleId"]
        line,text,_=mb._front(c)
        if k in index:
            if "saga" in line.split():
                fading[k]="saga"
            if "when you play another land, sacrifice" in text:
                fading[k]="city"
            continue
        if len(slots[k])!=1 or not (p:=_spell(c,tribe)):
            continue
        spells[k]=p
        if p.action=="untap":
            engines.add(k)
        if p.member and "artifact" in line.split():
            members.add(k)
    if len(engines)!=1 or not members:
        return ()
    engine=next(iter(engines))
    matches=defaultdict(set)
    for name,groups in selected:
        if len(groups)==3 and all(len(g)==1 for g in groups):
            pieces={g[0] for g in groups}
            if {head,engine}<=pieces:
                matches[name].update(pieces&members)
    if not any(matches.values()):
        return ()
    args=(bonus,tuple(positions),sum(len(slots[k]) for k in index),tuple(sorted(index.items())),
          tuple(sorted(spells.items())),tuple(sorted(fading.items())))
    reports=[]
    for name,targets in sorted(matches.items()):
        if not targets:
            continue
        masks=_run(head,engine,frozenset(targets),*args)
        if masks:
            reports.append((name,masks))
    return tuple(reports)


def window(masks,turn):
    out=defaultdict(int)
    for (name,when),bits in masks:
        if when<=turn:
            out[name]|=bits
    return out
