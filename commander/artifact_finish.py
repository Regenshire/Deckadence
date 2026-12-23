"""Test artifact thresholds at upkeep. Only a copy of one legal target
enters before the same-name check. An ordinary artifact total is separate.
"""
from collections import Counter
from functools import lru_cache
from random import Random
import re
from typing import NamedTuple

from . import mana_base as mana
from .counter_finish import number
from .resource_roles import rules
from .turn_finish import TRIALS, _combine, _open, _paid

_NAMED = re.compile(r"at the beginning of your upkeep, create a token that's a copy of enchanted artifact\. "
                    r"then if you control (\w+) or more artifacts with the same name as one another, you win the game\.")
_TOTAL = re.compile(r"(?:^| — )at the beginning of your upkeep, if you control (\w+) or more artifacts, you win the game\.$")
_SEARCH = "sacrifice five treasures: search your library for an artifact or dragon card, put that card onto the battlefield"
_TYPES = ("creatures you control are every creature type. the same is true for creature spells you control "
          "and creature cards you own that aren't on the battlefield.")
_STEAL = "whenever this creature deals combat damage to a player, gain control of all artifacts that player controls."


def requirement(t,win):
    if "enchant artifact you control" in t and (m:=_NAMED.fullmatch(win)):
        return "sameName",number(m[1])
    if m:=_TOTAL.search(win):
        return "artifactTotal",number(m[1]) or {"thirty":30,"forty":40,"fifty":50}.get(m[1])


_FETCH = re.compile(r"^sacrifice (?:two|three|four|five|six|seven|eight|nine|ten|[1-9]\d*) (treasures|artifacts): search your library for "
                    r"an artifact(?: or [a-z]+)? card, put (?:that card|it) onto the battlefield(?:, then shuffle)?\.$")


def search_supported(cards,pieces,results=None,*,dragon=False):
    """Require the repeated payment and search on an actual loop piece.

    An archived result alone cannot fetch a mill outlet after an effect has
    changed. Sacrifice works with tapped Treasures. Paid activations, limits
    and hand-only searches need separate verification.
    """
    for c in cards:
        if c["oracleId"] not in pieces or c["role"] not in ("main","commander","partner") or c.get("unknown"):
            continue
        for line in mana._front(c)[1].splitlines():
            match=_FETCH.fullmatch(line)
            if not match or (dragon and not line.startswith(_SEARCH)):
                continue
            if dragon or (match[1]=="treasures" and treasures(results or set())):
                return True
            if match[1]=="artifacts" and "infinite artifact tokens" in (results or set()):
                return True
    return False


def library_routes(cards,pieces):
    """Both five-Treasure searches have to find legal library targets."""
    if not search_supported(cards,pieces,dragon=True):
        return {}
    enablers=[]
    outlets={}
    for c in cards:
        key=c["oracleId"]
        if c["role"]!="main" or key in pieces or c.get("unknown"):
            continue
        line,text,_=mana._front(c)
        types=line.split()
        if "artifact" in types and _TYPES in rules(text):
            enablers.append(key)
        if "creature" in types and any(_TOTAL.search(r) for r in rules(text).splitlines()):
            outlets[key]="artifact" in types or "dragon" in types or "changeling" in text.splitlines()
    return {k:([] if direct else sorted(enablers)) for k,direct in outlets.items() if direct or enablers}


def treasures(results):
    return ("infinite artifact tokens" in results and
            any(r in ("infinite tapped treasure tokens","infinite treasure tokens") for r in results) and
            any(r.startswith("put all artifact cards") and "onto the battlefield" in r for r in results))


def _chain(cards,catalog,key):
    present={c["oracleId"] for c in cards}
    options=[]
    for row in (catalog or {}).get("included",[]) or []:
        if (any(row.get(k) for k in ("missing","wrongZone","requires","setupRequirement","prerequisites")) or
                row.get("pairType")=="opponent" or not treasures({r.lower() for r in row.get("results",())})):
            continue
        parts=row.get("pieces") or []
        ids={p.get("oracleId") for p in parts}
        if not (2<=len(ids)==len(parts)<=3 and ids<=present and all(p.get("quantity",1)==1 for p in parts)):
            continue
        found=library_routes(cards,ids)
        if key in found:
            options.append((sorted(ids),found[key][:1]))
    if options:
        parts,setup=min(options,key=lambda pair:(len(pair[0]),pair))
        return dict(parts=parts,setup=setup)


class Play(NamedTuple):
    price: tuple
    artifact: bool
    copyable: bool
    permanent: bool
    role: str
    energy: int


def _role(text):
    for clause,role in [
        ("at the beginning of your upkeep, investigate.","upkeep"),
        ("whenever a land you control enters, investigate.","landfall"),
        ("at the beginning of combat on your turn, if you control your commander, create a 1/1 colorless thopter artifact creature token","lieutenant"),
        ("{1}, {t}: create a food token.","food"),
        ("{4}, {t}: investigate.","glass"),
        ("if you would create a clue, food, or treasure token, instead create one of each.","factory"),
        ("whenever you investigate for the first time each turn, investigate an additional time.","again"),
        ("whenever you cast an artifact spell, you get {e}","power"),
        ("pay {e}{e}{e}: create a tapped 3/3 colorless robot artifact creature token","robot"),
        ("when this creature enters, create two 1/1 colorless thopter artifact creature tokens","thopters"),
        ("when this enchantment enters, create a number of food tokens equal to the number of opponents you have","food3"),
        ("when this creature enters, investigate x times, where x is the number of opponents you have","clue3"),
    ]:
        if clause in text:
            return role
    if m:=re.search(r"^when this (?:creature|enchantment) enters, investigate( twice)?\.",text,re.M):
        return "clue2" if m[1] else "clue1"
    return ""


def _play(c,key):
    line,raw,code=mana._front(c)
    t=rules(raw)
    price=mana.cost(code)
    types=line.split()
    if (not price or "land" in types or price[0]>9 or re.search(
            r"additional cost|cast this spell only|cumulative upkeep|^station\b|^level |: level |"
            r"at the beginning of your upkeep, sacrifice|when [^.\n]* enters, sacrifice",t,re.M)):
        return
    permanent=not ({"instant","sorcery"} & set(types))
    artifact="artifact" in types
    if "creature" in types and str(c.get("toughness"))=="0" and "enters with" not in t:
        return
    target=artifact and "legendary" not in types and not re.search(
        r"\bshroud\b|\bprotection from\b|can.t be enchanted|^ward |^sunburst|enters with x",t,re.M)
    role=_role(t)
    energy=re.search(r"^when this (?:creature|artifact|equipment) enters, you get ((?:\{e\})+)\s*\.",t,re.M)
    if c["oracleId"]!=key and c["role"]=="main" and not (artifact or role or energy):
        return
    return Play(price,artifact,target,permanent,role,energy[1].count("{e}") if energy else 0)


def measure(cards,catalog,key,check):
    kind,need=check
    target=next(c for c in cards if c["oracleId"]==key)
    note=dict(kind=kind,needed=need,coverage=0.,supported=False,sources=[])
    if not need:
        return note
    if kind=="artifactTotal":
        note["theft"]=_STEAL in rules(mana._front(target)[1])
        if route:=_chain(cards,catalog,key):
            note["chain"]=route
    slots=tuple(sorted(c["oracleId"] for c in cards if c["role"]=="main" for _ in range(c["quantity"])))
    if len(slots) not in (98,99) or slots.count(key)!=1:
        return note
    try:
        index={}
        mana._inputs(cards,land_index=index)
        lands={k:l for k,l in index.items() if not (l.restrict or l.search or l.back_face or l.fixed_choice or
                                                   l.entry=="bounce" or l.minimum_lands) and (l.mana or l.artifact)}
        options={c["oracleId"]:p for c in cards if (p:=_play(c,key))}
        leaders=tuple(sorted(c["oracleId"] for c in cards if c["role"]!="main" and c["oracleId"] in options))
        safe={c["oracleId"] for c in cards if c["oracleId"] in lands and lands[c["oracleId"]].artifact
              and "legendary" not in mana._front(c)[0].split() and "shroud" not in mana._front(c)[1]}
        if key not in options:
            return note
        values=_trials(key,need,kind=="sameName",slots,leaders,tuple(sorted(lands.items())),
                       tuple(sorted(options.items())),frozenset(safe))
    except (KeyError,TypeError,ValueError,IndexError,AttributeError,ArithmeticError):
        return note
    turns,cast,copied,other,missing,robot,helpers=values
    note.update(bySeven=turns[0],byEight=turns[1],byNine=turns[2],byTen=turns[3],cast=cast,
                coverage=sum(turns)/4,supported=bool(turns[-1]),trials=TRIALS,sources=list(helpers))
    if kind=="sameName":
        note.update(copied=copied,another=other,robots=robot)
    elif cast:
        note["shortfall"]=missing
    return note


def _group(values,legal,ongoing):
    """An Aura may copy a rock while a different token name wins."""
    return max((k for k in values if k in legal and values[k]>0),
               key=lambda k:(values[k],k=="Clue" and ongoing,k in ("Clue","Food","Thopter","Robot")),default=None)


@lru_cache(maxsize=96)
def _trials(key,need,named,slots,leaders,land_rows,play_rows,legal_lands):
    options=dict(play_rows)
    lands=dict(land_rows)
    lib=list(slots)
    lib.remove(key)
    rng=Random(313521)
    hits=[0]*4
    cast=copied=other=missing=robots=0
    helpers=set()
    # Setup ranking is independent of the names of the individual cards.
    priority={k:(6 if p.role in ("upkeep","landfall","robot") else
                 5 if p.role in ("food","glass","lieutenant","power","factory","again") else
                 4 if p.energy or p.role else 2 if p.artifact else 1) for k,p in play_rows}

    for _ in range(TRIALS):
        pile=lib.copy()
        rng.shuffle(pile)
        hand=[key]+[pile.pop() for _ in range(6)]
        zone=list(leaders)
        field=[]
        pool=()
        board=Counter()
        legal={"Clue","Thopter","Food","Robot","Treasure"}|legal_lands
        state=Counter()
        target=None
        energy=0
        used=set()
        built=False

        def produce(name,n):
            if n and state["factory"] and name in ("Clue","Food","Treasure"):
                for token in ("Clue","Food","Treasure"):
                    board[token]+=n
            elif n:
                board[name]+=n

        def investigate(n):
            nonlocal investigated
            if n:
                produce("Clue",n+(0 if investigated else state["again"]))
                investigated=True

        def enters(p):
            nonlocal energy
            state[p.role]+=1
            energy+=p.energy
            if p.role.startswith("clue"):
                investigate(int(p.role[-1]))
            elif p.role=="thopters":
                board["Thopter"]+=2
            elif p.role=="food3":
                produce("Food",3)

        for turn in range(1,11):
            investigated=False
            # Order own upkeep triggers favorably. The check on the Aura
            # occurs after its copy, before any entry triggers of that copy.
            # An intervening "if" on a total must hold at the start
            # of upkeep. Only the Aura can order investigation first.
            if named:
                investigate(state["upkeep"])
            if target:
                if named:
                    produce(target,1)
                maximum=max(board.values(),default=0) if named else sum(board.values())
                if maximum>=need:
                    for i in range(max(0,turn-7),4):
                        hits[i]+=1
                    if named:
                        copied+=int(board[target]>=need)
                        other+=int(board[target]<need)
                    helpers.update(used)
                    break
                if turn==10:
                    missing+=need-maximum
                if named and target in options:
                    enters(options[target])
            if turn==10:
                break
            if not named:
                investigate(state["upkeep"])
            hand.append(pile.pop())
            available=pool
            k=max((k for k in hand if k in lands),
                  key=lambda k:(lands[k].mana.bit_count(),lands[k].artifact),default=None)
            if k:
                hand.remove(k)
                land=lands[k]
                ready=_open(land,field,turn)
                field.append(land)
                if land.mana:
                    pool=tuple(sorted((*pool,land.mana)))
                    if ready:
                        available=pool
                if land.artifact:
                    board[k]+=1
                    used.add(k)
                investigate(state["landfall"])
            spent=(0,())
            for _ in range(2):
                prospect=_group(board,legal,state["upkeep"] or state["landfall"]) if named and not target else None
                choices=[k for k in hand+zone if k in options and
                         (k!=key or not named or prospect) and _paid(available,_combine(spent,options[k].price))]
                if not choices:
                    break
                k=max(choices,key=lambda k:(k==key,priority[k],-options[k].price[0]))
                p=options[k]
                spent=_combine(spent,p.price)
                if k in zone:
                    zone.remove(k)
                    if p.permanent:
                        state["leader"]+=1
                else:
                    hand.remove(k)
                if k==key:
                    cast+=1
                    target=prospect if named else key
                    if named and target in options:
                        used.add(target)
                else:
                    used.add(k)
                if p.artifact:
                    energy+=state["power"]
                    board[k]+=1
                    if p.copyable:
                        legal.add(k)
                enters(p)
            # Each supported activation needs its own untapped permanent
            # and its share of the same turn's mana. Energy cannot be reused.
            for mode,fee in (("food",1),("glass",4)):
                for _ in range(state[mode]):
                    price=_combine(spent,(fee,()))
                    if not _paid(available,price):
                        break
                    spent=price
                    if mode=="glass":
                        investigate(1)
                    else:
                        produce("Food",1)
            if state["robot"] and energy>=3:
                board["Robot"]+=energy//3
                energy%=3
                built=True
            if state["leader"]:
                board["Thopter"]+=state["lieutenant"]
            # Discard unsupported cards first, keeping the held goal.
            while len(hand)>7:
                hand.remove(min(hand,key=lambda k:(k==key,priority.get(k,0),k in lands)))
        robots+=int(built)
    return (tuple(x/TRIALS for x in hits),cast/TRIALS,copied/TRIALS,other/TRIALS,
            missing/max(1,cast),robots/TRIALS,tuple(sorted(helpers)))


def outlet_access(cards,paths,selected):
    """After a verified artifact search loop, can the actual outlet be
    fetched? If drawn, it needs a real payment instead. Check the board
    on turn five, independently of early setup, before any extra draws.
    """
    if not selected or any(not r.startswith("Artifact chain with ") for r in selected):
        return
    play={c["oracleId"]:c for c in cards}
    combos={}
    for p in paths:
        if p["kind"] not in selected:
            continue
        if p["kind"]=="Artifact chain with upkeep win":
            combos.update(library_routes(cards,p["parts"]))
        else:
            combos.update({oid:[] for oid in p["converters"]})
    if not combos:
        return
    size=sum(c["quantity"] for c in cards if c["role"]=="main")
    if size not in (98,99):
        return
    lands,rocks,_,_=mana._inputs(cards)
    slots=mana._nonland_slots(cards,lands,rocks)
    if len(slots)+len(lands)!=size:
        return
    turn=5
    solve,permits=mana._solver(size,lands,rocks)
    hands=mana._hands(size,len(lands))[turn]
    masks={c["oracleId"]:hands[i] for i,c in slots}
    found=available=0

    def payable(k):
        line,_,code=mana._front(play[k])
        price=mana.cost(code)
        return solve(price,None,(),False,permits(line),turn)[2] if price and price[0]<=turn else 0

    for oid,helpers in sorted(combos.items()):
        if oid not in masks or any(k not in masks for k in helpers):
            return
        # A creature already drawn can be cast without the type effect.
        # If it remains in the library, at most one type effect is needed.
        in_library=mana.FULL ^ masks[oid]
        direct=in_library
        if helpers:
            direct=alternative=0
            for k in helpers:
                direct|=in_library & ~masks[k]
                alternative|=in_library & masks[k] & payable(k)
            available|=alternative
        found|=direct
        available|=direct | (masks[oid] & payable(oid))
    return dict(turn=turn,search=found.bit_count()/mana.TRIALS,
                cast=(available & ~found).bit_count()/mana.TRIALS,
                fraction=available.bit_count()/mana.TRIALS)


def descriptions(cards,paths,selected):
    """Show all mandatory links together. Distinct outlets are alternatives."""
    names={c["oracleId"]:c["card_name"] for c in cards}
    rows={}
    for p in paths:
        name=p["kind"]
        if not (name in selected and name.startswith("Artifact chain with ")):
            continue
        parts=sorted(names[k] for k in p["parts"])
        if name=="Artifact chain with upkeep win":
            outlets=[]
            for k,helpers in library_routes(cards,p["parts"]).items():
                if helpers:
                    outlets.extend(names[h]+" then "+names[k] for h in helpers)
                else:
                    outlets.append(names[k])
        else:
            outlets=[names[k] for k in p["converters"]]
        rows[name,tuple(parts)]=dict(name=name,selected=True,pieces=parts,outlets=sorted(outlets),
                                     mana="",condition=" ".join(p["setup"]))
    return [rows[k] for k in sorted(rows)]
