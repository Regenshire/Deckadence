"""Pay for the commander and the cards that use its permission.

Compare the first two uses by turn seven. Report the individual stages so
a revealed card, a paid spell and a resolved trigger cannot be confused.
"""
import re
from collections import Counter
from functools import lru_cache
from typing import NamedTuple

from . import trigger_clock as clock, mana_base as mana, top_reveal as top, evoke_clock

_DISCOVER=re.compile(r"whenever ([^.\n]+?) or another (\w+) you control enters, you may discover x, "
                     r"where x is that creature's toughness\. do this only once each turn\.")
_EVOKE=re.compile(r"(\w+) permanent spells you cast from your hand gain evoke \{(\d+)\} as you cast them\.")
_TUTOR=re.compile(r"when ([^.\n]+?) enters, search your library for an? (\w+) card, reveal it, put it into your hand, then shuffle\.")
_MILL=re.compile(r"whenever an? (\w+) you control attacks, mill three cards\.")
_TYPES="each land with an everything counter on it is every land type in addition to its other types."
_FORBID=re.compile(r"additional cost to cast|cast this spell only|cast .+ only|can't cast this spell|unless you sacrifice")
_TEAM=("creatures you control are every creature type.",
       "creatures you control are the chosen type in addition to their other types.")


class Face(NamedTuple):
    line: str
    price: tuple
    value: int
    member: bool
    stat: int
    tag: str
    event: evoke_clock.Event=evoke_clock.Event()


def _plan(text,line,name):
    if (m:=_MILL.search(text)) and m[1] in line.split() and (
            "whenever a permanent card is put into your graveyard from your library, exile it with a croak counter on it." in text
            and "you may play lands and cast spells from among cards you own in exile with croak counters on them." in text):
        return "exilePlay",m[1],0
    if (m:=_EVOKE.search(text)) and f"whenever you sacrifice a nontoken {m[1]}, create a token that's a copy of it." in text:
        return "evoke",m[1],int(m[2])
    names=(name,name.split(",")[0],"this creature")
    if (m:=_DISCOVER.search(text)) and m[1] in names:
        return "discover",m[2],0
    if (m:=_TUTOR.search(text)) and m[1] in names and m[2] in line.split() and (
            f"{m[2]} you control get +1/+1 for each other {m[2]} you control" in text):
        return "typedTeam",m[2],0
    if _TYPES in text and "enters or attacks, put an everything counter on each of up to one target land" in text:
        return "landTypes","",0


def _stat(card):
    raw=(card.get("faces_json") or [card])[0].get("toughness")
    return int(raw) if str(raw).isdigit() else 0


def _land_tag(line,rule):
    if "land" not in line.split():
        return ""
    if "this land is every nonbasic land type." in rule:
        return "all"
    if "{t}: add {c} for each locus on the battlefield." in rule:
        return "post"
    if "where x is the number of other gates you control" in rule and "{2}, {t}:" in rule:
        return "gateMana"
    if "if you control an urza's" in rule and "instead." in rule:
        return "trio"


def _face(c,member,kind):
    line,rule,code=mana._front(c)
    types=set(line.split())
    creature="creature" in types
    front=(c.get("faces_json") or [c])[0]
    mv=front.get("mana_value")
    price=mana.cost(code) if not _FORBID.search(rule) and "{X}" not in code else None
    if c.get("layout")=="split":
        price=None
    tribe=member
    member=bool(member and (member in types or "Changeling" in (c.get("keywords") or ()) or
                             re.search(r"(?m)^changeling\b",rule)))
    tag=""
    if kind=="landTypes":
        tag=_land_tag(line,rule)
    elif kind=="exilePlay":
        if "land" in types:
            tag="land"
        elif types.intersection({"artifact","creature","planeswalker","enchantment","battle"}) and "aura" not in types:
            tag="permanent"
    elif kind=="discover":
        # Taking a situational spell in hand is still a card. Count saved
        # mana only for a cast with no mandatory target or alternate fee.
        if price and "land" not in types and not re.search(r"\btarget\b|choose one|additional cost|^enchant ",rule,re.M):
            tag="free"
    elif kind=="typedTeam" and any(x in rule for x in _TEAM) and types.intersection({"enchantment","artifact"}):
        tag="team"
    elif kind=="evoke" and member and creature:
        # Do not credit an existing evoke cost, variable discount or a
        # conditional sacrifice. The token is temporary and is never cast.
        if price and "evoke " not in rule and "less to cast" not in rule and "this spell costs" not in rule:
            tag="copy"
    return Face(line,price,int(mv) if isinstance(mv,(int,float)) else (price[0] if price else -1),
                member,_stat(c),tag,evoke_clock.identify(c,member,price,tribe) if kind=="evoke" else evoke_clock.Event())


def _best(t,options,faces):
    choices=[]
    for k in options:
        f=faces[k]
        if f.price and (spent:=t.pay(f.price,f.line)) is not None:
            choices.append((f.value,k,spent))
    if choices:
        _,k,spent=max(choices)
        t.spend(spent)
        return k


def _discover(pile,faces,limit):
    rest=[]
    while pile:
        k=pile.pop()
        f=faces[k]
        if "land" not in f.line.split() and 0<=f.value<=limit:
            pile[:0]=rest
            return k
        rest.append(k)
    pile[:0]=rest


def _discover_turns(t,faces,toughness,turn,out):
    # Once on entry. The next trigger needs a separate Dinosaur, from
    # the hand, on a later turn. The first discover cannot chain itself.
    for use in (1,2):
        if use==2:
            for _ in range(turn+1,clock.END+1):
                t.start((0,()))
                k=_best(t,(k for k in t.hand if faces[k].member and faces[k].stat and
                           "creature" in faces[k].line.split()),faces)
                if k:
                    t.hand.remove(k)
                    toughness=faces[k].stat
                    out["repeat"]+=1
                    break
                t.cleanup()
            else:
                break
        hit=_discover(t.pile,faces,toughness)
        if hit:
            out["cards"]+=1
            out["saved"]+=faces[hit].value if faces[hit].tag=="free" else 0
            out["free"]+=faces[hit].tag=="free"
            if use==1:
                out["productive"]+=1


def _exile(t,faces,turn,haste,out):
    available=[]
    uses=played=0
    for step in range(turn,clock.END+1):
        if step>turn:
            t.start((0,()))
        if (step>turn or haste) and uses<2:
            uses+=1
            for _ in range(3):
                k=t.pile.pop()
                if faces[k].tag:
                    available.append(k)
                    out["exiled"]+=1
        if not t.drops:
            land=next((k for k in available if k in t.lands and faces[k].tag=="land" and
                       t.lands[k].mana and t.lands[k].entry!="bounce"),None)
            if land:
                available.remove(land)
                t.hand.append(land)
                if t.drop(0)==land:
                    out["landPlays"]+=1
                    played+=1
        # The commander already consumed this turn's spell mana.
        if step>turn and (key:=_best(t,(k for k in available if faces[k].tag=="permanent"),faces)):
            available.remove(key)
            played+=1
        t.cleanup()
    out["attacked"]+=uses>0
    out["cards"]+=played
    out["productive"]+=played>0


def _team(t,faces,turn,out):
    # Prefer a castable creature with the tutor. A noncreature with
    # changeling is legal to find but cannot increase attacking power.
    candidates=[k for k in t.pile if faces[k].member and faces[k].price and "creature" in faces[k].line.split()]
    if candidates:
        k=min(candidates,key=lambda k:(faces[k].price[0],k))
        t.pile.remove(k)
        t.rng.shuffle(t.pile)
        t.hand.append(k)
        out["found"]+=1
    members=1
    other=0
    shared=False
    for step in range(turn+1,clock.END+1):
        t.start((0,()))
        choices=[k for k in t.hand if faces[k].price and
                 ("creature" in faces[k].line.split() or (not shared and faces[k].tag=="team"))]
        choices.sort(key=lambda k:(not faces[k].member,faces[k].tag!="team",faces[k].price[0]))
        ready=members
        for k in choices:
            f=faces[k]
            if (spent:=t.pay(f.price,f.line)) is None:
                continue
            t.hand.remove(k)
            t.spend(spent)
            if f.tag=="team":
                members+=other
                ready+=other
                shared=True
            elif shared or f.member:
                members+=1
            else:
                other+=1
            break
        if step==clock.END:
            out["bonusPower"]+=ready*(members-1)
            out["productive"]+=members>=2
            out["team"]+=members>=3
        t.cleanup()


def _land_output(t,faces,marked):
    types=[set(faces[k].line.split()) for k in t.field]
    wild={i for i,k in enumerate(t.field) if faces[k].tag=="all" or i in marked}
    count=lambda tag:sum(i in wild or tag in row for i,row in enumerate(types))
    extra=0
    available=Counter(t.ready)
    for k in t.field:
        if not available[k]:
            continue
        available[k]-=1
        tag=faces[k].tag
        if tag=="trio" and (wild or all(count(x) for x in ("tower","mine","power-plant"))):
            extra+=2 if "tower" in faces[k].line.split() else 1
        if tag=="post":
            extra+=max(0,count("locus")-1)
        if tag=="gateMana" and len(t.ready)>=3:
            extra+=max(0,count("gate")-4)
    return extra


def _types(t,faces,turn,out):
    # Mark different lands. A land already supplying every type does
    # not benefit. Keep track of repeated names through fetches.
    marks=Counter()
    t.prefer={k for k in t.lands if faces[k].tag in ("trio","post","gateMana","all")}
    for step in range(turn,clock.END+1):
        if step>turn:
            t.start((0,()))
        used=marks.copy()
        marked=set()
        for i,k in enumerate(t.field):
            if used[k]:
                marked.add(i)
                used[k]-=1
        if step==clock.END:
            before=_land_output(t,faces,set())
            extra=_land_output(t,faces,marked) if step>turn else 0
            out["extra"]+=extra
            out["natural"]+=before if step>turn else 0
            out["productive"]+=extra>0
            break
        choices=[i for i,k in enumerate(t.field) if i not in marked and faces[k].tag!="all" and t.lands[k].mana]
        if choices:
            i=min(choices,key=lambda j:sum(x in faces[t.field[j]].line.split() for x in ("locus","gate")))
            marks[t.field[i]]+=1


@lru_cache(maxsize=64)
def _run(slots,price,line,land_rows,tool_rows,rows,kind,stat,fee,seed,trials,leader_colors):
    lands,tools,faces=dict(land_rows),dict(tool_rows),dict(rows)
    queries={q:top._search(lands,q) for q in
             {l.search for l in lands.values() if l.search} | {m.output for m in tools.values() if m.kind=="search"}}
    out=Counter(dict.fromkeys(("entered","productive","cards","saved","free","repeat","attacked","exiled",
                                "landPlays","copies","short","found","bonusPower","team","extra","natural"),0))
    if kind=="evoke":
        out.update(dict.fromkeys(evoke_clock.NAMES,0))
    for j in range(trials):
        t=clock.Table(slots,lands,tools,queries,seed+j)
        if kind=="evoke":
            evoke_clock.arrive(t,faces,price,line,fee,leader_colors,out)
            continue
        turn,visit=clock._arrival(t,price,line)
        if not turn:
            continue
        out["entered"]+=1
        if kind=="discover":
            _discover_turns(t,faces,stat,clock.END if visit else turn,out)
        elif not visit:
            if kind=="exilePlay":
                _exile(t,faces,turn,t.haste,out)
            elif kind=="typedTeam":
                _team(t,faces,turn,out)
            else:
                _types(t,faces,turn,out)
    return tuple((k,v/trials) for k,v in out.items())


def measure(cards,leader,*,seed=104729,trials=clock.TRIALS):
    line,text,code=mana._front(leader)
    plan=_plan(text,line,(leader.get("card_name") or "").lower())
    if not plan or not (price:=mana.cost(code)) or not 1<=price[0]<=clock.END:
        return
    kind,member,fee=plan
    if kind=="discover" and not _stat(leader):
        return
    slots=tuple(sorted(c["oracleId"] for c in cards if c["role"]=="main" for _ in range(c["quantity"])))
    if len(slots) not in (98,99):
        return
    lands={}
    _,rocks,_,_=mana._inputs(cards,land_index=lands)
    faces={c["oracleId"]:_face(c,member,kind) for c in cards if c["role"]=="main"}
    tools=clock._tools(cards,rocks,price,line,text)
    if kind=="evoke":
        tools={k:m for k,m in tools.items() if not faces[k].event.support and m.kind in ("mana","search","treasure")}
    for k,l in lands.items():
        # Paying two to convert Gate count into mana cannot fix the
        # commander's first colored pip at no cost.
        if faces[k].tag=="gateMana":
            lands[k]=l._replace(mana=clock.ml.mask("C"))
    raw=dict(_run(slots,price,line,tuple(sorted(lands.items())),tuple(sorted(tools.items())),
                  tuple(sorted(faces.items())),kind,_stat(leader),fee,seed,trials,tuple(leader.get("colors") or ())))
    common=("entered","productive")
    keys={"exilePlay":("attacked","cards","exiled","landPlays"),"typedTeam":("team","bonusPower","found"),
          "landTypes":("extra","natural"),"discover":("cards","saved","free","repeat"),"evoke":evoke_clock.NAMES}
    targets=sorted(k for k,f in faces.items() if f.member or (f.tag and kind!="discover"))
    data=dict(kind=kind,through=clock.END,trials=trials,targets=targets,fee=fee,subtype=member.title(),
              units=raw["saved"]/2+raw["extra"],**{k:raw[k] for k in common+keys[kind]})
    if kind=="evoke":
        data["contributions"]=evoke_clock.breakdown(faces,raw)
    return data
