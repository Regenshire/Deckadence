"""Follow an evoked original, its sacrifice and the new token.

An entering token never casts a spell or pays evoke. A card returned to
hand can be cast again with another payment. Count only paid multipliers
and require a funded recast before recording a repeatable line.
"""
from collections import Counter
import re
from typing import NamedTuple

from . import mana_base as mana, trigger_clock as clock, evoke_support as es


class Event(NamedTuple):
    colors: tuple=()
    native: tuple=()
    pitch: str=""
    entry: str=""
    on_cast: int=0
    attack: bool=False
    discount: bool=False
    eligible: bool=False
    support: str=""
    tribe: str=""
    any_return: bool=False


NAMES=("copies","short","saved","productive","doubled","extraTriggers","recurring","native",
       "pitch","drawn","returned","recast","castDraw","potential","drain","multiple","castOnly",
       "casts","sameTurn","sameRecast","multiplied","copiedAgain","setupPaid","loop","loopKeepsBodies",
       "respond","exposed","originalBonus","discounted", "spentTokens","onEntry")
_COLOR={"black":"B","blue":"U","white":"W","green":"G","red":"R"}
_NUMBER={"a":1,"one":1,"two":2,"three":3,"four":4}
_MANA=re.compile(r"(?m)^evoke ((?:\{[\dwubrg]+\})+)")
_PITCH=re.compile(r"(?m)^evoke—exile (?:a|an) (\w+) card from your hand\.")


def _entry(text,subject):
    # Match the creature itself. "Whenever another creature enters" is
    # a potential board engine, never a trigger on that creature itself.
    for rule in text.splitlines():
        m=re.search(r"\bwhen(?:ever)? (this creature|"+re.escape(subject)+r")"
                    r"(?: or another \w+ you control)? enters( or attacks)?, (.+)",rule)
        if not m:
            continue
        body=m[3]
        if body.startswith("if you cast") or "if it was cast" in body:
            return "castOnly",False
        if "destroy all artifacts and enchantments" in body:
            return "wipe",False
        if "you may reveal an elemental, island, or mountain card" in body:
            return "selectMember",False
        if "look at the top" in body and "into your hand" in body:
            return ("select4" if "top four" in body else "select"),False
        if "if " in body or "sacrifice another" in body or "when you do" in body:
            return "conditional",False
        if re.search(r"return target (?:creature )?card from your graveyard to your hand",body):
            return "return",False
        if "returns any number of cards of that type from their graveyard to their hand" in body:
            return "shared",False
        if "each opponent loses" in body and "draw a card" in body:
            return "drain",bool(m[2])
        if (draw:=re.match(r"(?:you )?draw (a|one|two|three|four) cards?\.",body)):
            return "draw"+str(_NUMBER[draw[1]]),False
        if "draw cards equal to the number of colors among permanents you control" in body:
            return "vivid",False
        if re.search(r"\btarget\b",body) and "choose two" not in body:
            return "target",False
        return "other",bool(m[2])
    return "",False


def identify(card,member,price,tribe="elemental"):
    line,text,_=mana._front(card)
    colors=tuple(sorted((card.get("faces_json") or [card])[0].get("colors") or ()))
    support=es.support(text,tribe)
    if support=="ritual" and mana.cost(mana._front(card)[2])!=(1,(es.ml.mask("B"),)):
        support=""
    if not member or not price or "creature" not in line.split():
        return Event(colors,support=support,tribe=tribe)
    subject=(card.get("card_name") or "").lower().split(",")[0] or "this creature"
    entry,attack=_entry(text,subject)
    native=mana.cost(m[1].upper()) if (m:=_MANA.search(text)) else ()
    pitch=_COLOR.get(m[1],"") if (m:=_PITCH.search(text)) else ""
    cast=re.search(r"when you cast this spell, draw (a|one|two|three|four) cards?\.",text)
    discount=not (native or pitch or "less to cast" in text or "this spell costs" in text or
                  "convoke" in text or "evoke" in text)
    flexible="return target card from your graveyard to your hand" in text
    return Event(colors,native or (),pitch,entry,_NUMBER[cast[1]] if cast else 0,attack,discount,True,
                 support,tribe,flexible)


_LOOP_SUPPORT={"resonance","exile","doubleAltar","singleAltar"}
_SUPPORT=_LOOP_SUPPORT|{"entry","tribe","kindMana","incubator","imprint","shrink"}
_RETURNS={"return","shared"}
_CONDITIONAL={"conditional","target","wipe"}
_NO_REPEAT=_CONDITIONAL|{"","castOnly"}
_BLACK=es.ml.mask("B")
_C=es.ml.mask("C")


def _line(f):
    # Changeling also satisfies type-specific mana restrictions.
    return f.line+" "+f.event.tribe if f.member else f.line


def _expense(f,board):
    return clock._price(f.price,board.reduction(f))


def _price(pool,f,fee,hand,faces,board):
    # A pitch requires another physical card of that color. It never
    # yields a mana rebate or a repeatable cycle on its own.
    a=f.event
    discount=board.reduction(f)
    grant=(fee,())
    prices=[grant]+([a.native] if a.native else [])
    for mode in sorted(prices,key=lambda x:x[0]):
        after=es.pay(pool,clock._price(mode,discount),_line(f))
        if after is not None:
            return after,mode==a.native,None
    if a.pitch:
        choices=[k for k in hand if a.pitch in faces[k].event.colors]
        if choices:
            return pool,True,min(choices,key=lambda k:(faces[k].event.eligible,faces[k].value))
    return None


def _setup(t,faces,board,pool,turn):
    """Invest in a permanent only with time or funds left to use it."""
    candidates=[]
    recur=any(faces[k].event.entry in _RETURNS for k in t.hand)
    for k in t.hand:
        f=faces[k]
        role=f.event.support
        if not f.price or role not in _SUPPORT or k in board.paid:
            continue
        if role in board.active and role not in ("entry","tribe"):
            continue
        if role=="kindMana" and (turn==clock.END or "shrink" in board.active):
            continue
        if role=="shrink" and (t.rocks or board.tap):
            continue  # Do not preserve a one-toughness mana creature.
        if role in _LOOP_SUPPORT and (_LOOP_SUPPORT & board.active or not recur):
            continue
        if role in ("incubator","imprint","shrink") and board.discount>=2:
            continue  # Leave combinations of reducers for the combo catalog.
        after=es.pay(pool,_expense(f,board),_line(f))
        if after is None:
            continue
        pitch=None
        if role=="imprint":
            choices=[h for h in t.hand if h!=k and "creature" in faces[h].line.split()
                     and not faces[h].event.entry and not faces[h].event.support]
            if not choices:
                continue
            pitch=min(choices,key=lambda h:(faces[h].event.eligible,faces[h].value))
        # Do not spend the final turn on a setup that cannot be used.
        if turn==clock.END and len(after)<4:
            continue
        rank={"tribe":6,"resonance":7,"doubleAltar":7,"exile":7,"entry":5,
              "incubator":4,"shrink":3,"imprint":3,"kindMana":2,"singleAltar":1}[role]
        candidates.append((rank,k,after,pitch))
    if not candidates:
        return pool
    _,k,after,pitch=max(candidates,key=lambda r:r[:2])
    t.hand.remove(k)
    if pitch:
        t.hand.remove(pitch)
    board.add(faces[k],k)
    return after


def _draw(t,count):
    actual=min(count,len(t.pile))
    for _ in range(actual):
        t.hand.append(t.pile.pop())
    return actual


def _look(t,faces,limited):
    block=t.pile[-4:]
    del t.pile[-4:]
    k=next((key for key in reversed(block) if not limited or faces[key].member or
            {"island","mountain"}.intersection(faces[key].line.split())),None)
    if k is not None:
        block.remove(k)
        t.hand.append(k)
    t.pile[:0]=block
    return int(k is not None)


def _resolve(t,key,faces,board,out,copies):
    """Resolve the original once, then distinct entries of the new tokens.

    Sacrifice to evoke or a mana outlet happens exactly once. No other
    death or sacrifice is required to trigger additional token creation.
    """
    f=faces[key]
    event=f.event
    kind=event.entry
    out["castDraw"]+=_draw(t,event.on_cast)
    t.grave.append(key)
    if kind in ("","castOnly"):
        out["castOnly"]+=bool(event.on_cast or kind=="castOnly")
        return
    if kind in _CONDITIONAL:
        out["potential"]+=copies
        return
    base=board.entry_count
    repeated=copies*base
    out["originalBonus"]+=base-1
    if kind in _RETURNS:
        # Multiple copies have only one original to retrieve.
        t.grave.remove(key)
        t.hand.append(key)
        out["returned"]+=1
        repeated=1
    elif kind in ("select4","selectMember"):
        for _ in range(base):
            _look(t,faces,kind=="selectMember")
        repeat_hits=sum(_look(t,faces,kind=="selectMember") for _ in range(repeated))
        out["drawn"]+=repeat_hits
        repeated=repeat_hits
    elif kind.startswith("draw") or kind in ("drain","vivid","select"):
        amount=(int(kind[-1]) if kind.startswith("draw") else
                len(board.colors|set(event.colors)) if kind=="vivid" else 1)
        _draw(t,amount*base)
        out["drawn"]+=_draw(t,amount*repeated)
        if kind=="drain":
            out["drain"]+=1
    out["extraTriggers"]+=repeated
    out["multiplied"]|=int(base>1 and repeated>0)


def _ritual(t,faces,f,pool):
    # One black card can be cast during the evoke trigger. Its mana
    # arrives after the token retrieves the original. Only a general
    # card return effect can recover this instant on the subsequent cast.
    if not f.event.any_return:
        return
    for k in t.hand:
        if faces[k].event.support=="ritual":
            after=es.pay(pool,(1,(_BLACK,)),"instant")
            if after is not None:
                t.hand.remove(k)
                t.grave.append(k)
                return after,k


def _fund(t,faces,board,f,pool,fee,copies):
    """Return pool, repeatable resource count, tokens spent and ritual."""
    supplies=()
    consumed=0
    spell=None
    active=board.active
    if "resonance" in active:
        # Lower bound. Ignore additional creature types, tokens left
        # from previous casts and opposing boards.
        amount=(board.member_count+1)*(1+copies)*(1+board.entry)
        supplies=(es.Source(_C),)*amount
    elif f.event.entry in _RETURNS:
        need=max(0,fee-board.reduction(f))
        if "exile" in active:
            # Exiling the nontoken original would not be a sacrifice.
            # Choose one color and reserve the mana for creatures.
            if need:
                supplies=(es.Source(0,_BLACK,"creature"),)*(1+f.value)
                consumed=1
        elif "doubleAltar" in active or "singleAltar" in active:
            two="doubleAltar" in active
            amount=2 if two else 1
            consumed=min(copies,max(0,(need+amount-1)//amount-1))
            supplies=(es.Source(_C if two else 31),)*(amount*(consumed+1))
        elif (payment:=_ritual(t,faces,f,pool)) is not None:
            pool,spell=payment
            supplies=(es.Source(_BLACK),)*f.value
    return pool+supplies,supplies,consumed,spell


def _choose(t,faces,board,pool,fee,locked,pending):
    best=None
    rank=None
    for j,k in enumerate(t.hand):
        f=faces[k]
        a=f.event
        if not a.eligible or k in locked or ("shrink" in board.active and f.stat<=1):
            continue
        if a.support in _SUPPORT or a.entry=="wipe":
            continue
        gain=max(0,f.value-fee) if a.discount else 0
        if not (a.entry or a.on_cast or gain):
            continue
        priority=(k in pending,a.entry not in _NO_REPEAT,
                  a.entry in _RETURNS and bool(board.active&_LOOP_SUPPORT),
                  a.entry in ("draw2","drain","return","shared"),gain,f.value,k)
        if rank is not None and priority<=rank:
            continue
        cost=_price(pool,f,fee,t.hand[:j]+t.hand[j+1:],faces,board)
        if cost:
            best=k,cost,gain
            rank=priority
    return best
def arrive(t,faces,price,line,fee,colors,totals):
    """Reserve the actual commander payment before allowing a first cast."""
    board=es.Board(colors)
    for step in range(1,clock.END+1):
        cost=clock._price(price,board.discount)
        t.start(cost)
        pool=es.field(t)+board.tap
        rest=es.pay(pool,cost,line)
        if rest is not None:
            totals["entered"]+=1
            resolve(t,faces,step,fee,colors,totals,initial=(board,rest))
            return
        # Deploy a tribal mana creature on an earlier turn. Its mana is
        # restricted to the named kind and unavailable until untap.
        for k in t.hand:
            f=faces[k]
            role=f.event.support
            if role not in ("shrink","kindMana","incubator") or role in board.active:
                continue
            if role in ("shrink","incubator") and board.discount:
                continue
            if role=="shrink" and (t.rocks or board.tap):
                continue
            if role=="kindMana" and ("shrink" in board.active or board.tap):
                continue
            rest=es.pay(pool,f.price,_line(f)) if f.price else None
            if rest is None:
                continue
            t.treasure=tuple(s.mask for s in rest if s.treasure)
            t.hand.remove(k)
            board.add(f,k)
            break
        else:
            if "shrink" not in board.active:
                prior=Counter(t.hand)
                if t.prepare_one():
                    new=next((k for k in prior if k in t.tools and prior[k]>t.hand.count(k)),None)
                    if new and t.tools[new].kind=="mana" and "creature" in faces[new].line.split():
                        board.other_creature=True
        t.cleanup()


def resolve(t,faces,turn,fee,leader_colors,totals,*,initial=None):
    out=Counter()
    board,rest=initial or (es.Board(leader_colors),None)
    out["setupPaid"]=int(bool(board.active))
    prior=set()
    for step in range(turn if initial else turn+1,clock.END+1):
        if not t.pile:
            break
        if step==turn:
            pool=rest
        else:
            t.start((fee,()))
            pool=es.field(t)+board.tap
        start=len(board.active)
        pool=_setup(t,faces,board,pool,step)
        out["setupPaid"]|=int(len(board.active)>start)
        casts=set()
        locked=set()
        pending={}
        combat_draws=0
        returned_spell={}
        while t.pile and (use:=_choose(t,faces,board,pool,fee,locked,pending)):
            k,(after,native,pitch),gain=use
            f=faces[k]
            short=es.pay(pool,_expense(f,board),_line(f)) is None
            pool=after
            t.hand.remove(k)
            if pitch is not None:
                t.hand.remove(pitch)
                out["pitch"]+=1
            if not out["casts"]:
                out["respond"]=int(es.defended(t.hand,faces,pool,board))
                # Granted evoke survives removal in response to the
                # spell, but no sacrifice payoff is present afterward.
                out["exposed"]=1-out["respond"]
            out["onEntry"]|=int(step==turn)
            out["casts"]+=1
            out["native"]+=native
            out["short"]+=short
            out["saved"]+=gain
            out["discounted"]+=board.reduction(f)>0
            out["sameTurn"]|=int(bool(casts))
            out["sameRecast"]|=int(k in casts)
            out["recast"]+=k in prior
            casts.add(k)
            prior.add(k)
            copies=board.copy_count
            out["copies"]+=copies
            out["copiedAgain"]|=int(copies>1)
            if k in returned_spell:
                spell=returned_spell.pop(k)
                t.grave.remove(spell)
                t.hand.append(spell)
            pool,income,used,spell=_fund(t,faces,board,f,pool,fee,copies)
            out["spentTokens"]+=used
            if spell:
                returned_spell[k]=spell
            before=out["extraTriggers"]
            _resolve(t,k,faces,board,out,copies)
            out[("casts",k)]+=1
            out[("copies",k)]+=copies
            out[("entries",k)]+=out["extraTriggers"]-before
            out[("savings",k)]+=gain
            if f.event.entry=="drain" and f.event.attack:
                # Draw only after the precombat casting sequence ends.
                combat_draws+=(copies-used)*(1+board.tribe)
            if k in pending:
                # Demonstrate one fully paid recast. A repeatable state
                # is evidence once, never an unlimited score.
                out["loop"]=1
                out[("proof",k)]=1
                out["loopKeepsBodies"]|=int(pending[k])
                locked.add(k)
                del pending[k]
            elif f.event.entry in _RETURNS:
                # Prove the next payment using only renewable sources.
                # Reserve the ritual's black cost independently. A pitch
                # cannot substitute for a renewable card in this check.
                spare=es.pay(income,(1,(_BLACK,)),"instant") if spell else income
                if spare is not None and _price(spare,f,fee,(),faces,board):
                    pending[k]=copies>used
        _draw(t,combat_draws)
        t.treasure=tuple(s.mask for s in pool if s.treasure)
        t.cleanup()
    out["productive"]=out["casts"]>0
    out["multiple"]=out["casts"]>=2
    out["doubled"]=out["extraTriggers"]>0
    out["recurring"]=out["extraTriggers"]>=2
    for key in board.paid:
        out[("setup",key)]=1
    totals.update(out)


def breakdown(faces,raw):
    """Keep per-start averages independent of how often a card was drawn."""
    columns=("casts","copies","entries","savings","proof","setup")
    return {k:{metric:raw.get((metric,k),0.) for metric in columns}
            for k in sorted(faces) if ("casts",k) in raw or ("setup",k) in raw}
