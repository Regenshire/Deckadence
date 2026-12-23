"""Estimate the contribution of a payoff that needs an empty library.

Reserve one real payoff slot, then look for a legal, payable way to
empty the library. General combo evidence and command-zone routes have
their own tests. This one only measures the card's standalone pressure.
"""
from collections import Counter
from functools import lru_cache

from . import engine_clock, finish_pace, mana_base as mb, stack_finish as sf, trigger_clock as clock
from . import evoke_support as paid, win_requirements as wins

TRIALS=2048
THROUGH=(5,7,8,9,10)


def _trigger(card):
    line,text,_=mb._front(card)
    if ("creature" in line.split() and "when this creature enters" in text and
            "greater than or equal to the number of cards in your library, you win the game" in text):
        return "entry"
    if "if you would draw a card while your library has no cards in it, you win the game instead." in text:
        return "loyalty" if "planeswalker" in line and "+1: target player mills two cards. draw a card." in text else "nextDraw"
    if ("creature" in line.split() and "{t}: you draw a card and lose 1 life. "
            "then if your library has no cards in it, you win the game." in text):
        return "tap"
    return ""


def _direct(c,singleton):
    """A deliberate exile, with no unknown activation or graveyard reset."""
    line,rule,raw=mb._front(c)
    if not raw or "{X}" in raw or "as an additional cost" in rule or "cast this spell only" in rule:
        return False
    if "creature" in line.split() and rule=="when this creature enters, exile all cards from your library.":
        return True
    if "instant" in line.split():
        return bool(wins._CONSULT.match(rule) or singleton and
                    rule.startswith("exile the top card of your library.") and
                    "repeat this process until you put a card into your hand or you exile two cards with the same name" in rule)
    return "sorcery" in line.split() and rule=="exile your library."


def _outcome(trigger,turn,entered):
    if trigger=="tap" and (not entered or entered>=turn):
        return None
    return turn+int(trigger=="nextDraw")


def _permission(cards,targets):
    """An attacking commander can open a second zone for permanents."""
    usable=frozenset(c["oracleId"] for c in cards if c["oracleId"] in targets
                     and "creature" in mb._front(c)[0].split())
    if not usable:
        return
    for c in cards:
        if c["role"] not in ("commander","partner"):
            continue
        line,text,raw=mb._front(c)
        plan=engine_clock._plan(text,line,c["card_name"].lower())
        price=mb.cost(raw)
        if plan and plan[0]=="exilePlay" and price and "as an additional cost" not in text:
            permanents={"land","creature","artifact","enchantment","planeswalker","battle"}
            playable=frozenset(k["oracleId"] for k in cards if permanents.intersection(mb._front(k)[0].split()))
            return sf.Spell(price,line),usable,playable


def _attack(t,usable,playable,exiled,lands,price):
    # Keep these cards outside the hand. A missed land drop can use a
    # milled land, but only through the same ordinary land-drop rules.
    for _ in range(3):
        target=t.pile.pop()
        if target in usable:
            exiled.add(target)
        elif target in t.lands and target in playable:
            lands.append(target)
    if not t.drops:
        target=next((k for k in lands if t.lands[k].mana and t.lands[k].entry!="bounce"),None)
        if target is not None:
            t.hand.append(target)
            if t.drop(price[0])==target:
                lands.remove(target)
            else:
                t.hand.remove(target)


def _attempt(t,held,pool,key,entered,target,spells,searches,fast):
    """Use a drawn source or pay for a missing spell now.

    Top-deck searches are setup actions on a prior turn. Replacing a
    required draw with an assumed free draw would overstate access.
    """
    for other in target:
        options=([(None,())] if other in held else [
            (k,(q.price,)) for k in sorted(held & searches.keys())
            for q in searches[k] if q.target==other and not q.wait and other in t.pile])
        for tutor,fees in options:
            bills=fees+(spells[other],)+(() if entered else (spells[key],))
            for active,_ in sf._pools(pool,held,fast):
                if sf._fits(active,bills):
                    return other,tutor


@lru_cache(maxsize=128)
def _run(key,trigger,slots,land_rows,tool_rows,spell_rows,search_rows,fast_rows,permission,seed,trials):
    lands,tools,spells=dict(land_rows),dict(tool_rows),dict(spell_rows)
    searches,fast=dict(search_rows),dict(fast_rows)
    queries={q:clock.top._search(lands,q) for q in {l.search for l in lands.values() if l.search}}
    targets=tuple(sorted(set(spells)-{key},key=lambda k:(spells[k].cost,k)))
    if not targets or key not in spells or slots.count(key)!=1 or key in lands:
        return ()
    plans=tuple(sf.Route(key,k,(spells[key].cost[0]+spells[k].cost[0],
                                 spells[key].cost[1]+spells[k].cost[1]),"") for k in targets)
    price=plans[0].price
    priority=tools.keys()|fast.keys()|searches.keys()
    protected=set(spells)
    counts=Counter()
    for trial in range(trials):
        t=clock.Table(slots,lands,tools,queries,seed+trial,held=key)
        entered=leader=attacks=0
        exiled=set()
        land_plays=[]
        fetched={}
        for turn in range(1,11):
            goal=spells[targets[0]].cost if entered else price
            t.start(goal)
            if leader and turn>leader and attacks<2:
                _attack(t,permission[1],permission[2],exiled,land_plays,goal)
                attacks+=1
            held=set(t.hand)
            pool=paid.field(t)
            done=_outcome(trigger,turn,entered)
            if done and done<=10:
                attempt=_attempt(t,held|exiled,pool,key,entered,targets,spells,searches,fast)
                if attempt:
                    other,tutor=attempt
                    via="exile" if other in exiled else "same" if tutor else fetched.get(other,"natural")
                    counts[other]+=1
                    counts[via]+=1
                    for end in THROUGH:
                        if done<=end:
                            counts[end]+=1
                    break
            if turn==10:
                break
            if trigger!="entry" and not entered and sf._fits(pool,(spells[key],)):
                t.hand.remove(key)
                entered=turn
            elif (permission and not leader and not held.intersection(targets)
                  and not held.intersection(searches) and sf._fits(pool,(permission[0],))):
                leader=turn
            else:
                # A deployed payoff still supplies one role for a search.
                sf._prepare(t,held|exiled|{key},pool,plans,False,(),{},searches,fetched)
            sf._cleanup(t,protected,priority,set())
    return tuple(counts.items()) or ((10,0),)


def measure(cards,requirements,*,seed=392517,trials=TRIALS):
    active={k:set(row["sources"]) for k,row in requirements.items()
            if row.get("kind")=="empty" and row.get("supported") and row.get("sources")}
    if not active:
        return {}
    main={c["oracleId"]:c for c in cards if c["role"]=="main"}
    names=Counter(c["card_name"] for c in cards if c["role"]=="main" for _ in range(c["quantity"]))
    singleton=max(names.values(),default=0)==1
    flags={"tutor":{k for k,c in main.items() if "Tutors" in (c.get("roleTags") or {})
                  and "Land search" not in (c.get("roleTags") or {})}}
    output={}
    for key,targets in active.items():
        if key not in main or not (trigger:=_trigger(main[key])):
            continue
        # Never treat one card from a multi-card self-mill package as a
        # source. Preserve the existing evidence for unsupported packages.
        if not all(k in main and _direct(main[k],singleton) for k in targets):
            continue
        selected=targets|{key}
        slots,lands,tools,_,spells,_,_,search,fast=sf._setup(cards,(),flags,finish_pace._search_price,selected)
        if set(dict(spells))!=selected:
            continue
        search=tuple((k,tuple(q for q in opts if q.target in targets)) for k,opts in search
                     if any(q.target in targets for q in opts) and "onto the battlefield" not in mb._front(main[k])[1])
        # Paying a cost that mills or discards needs its own state. Do not
        # give the card a free mana ability in this narrow replay.
        tools=tuple((k,m) for k,m in tools if "mill a card:" not in mb._front(main[k])[1])
        permission=_permission(cards,targets)
        result=_run(key,trigger,slots,lands,tools,spells,search,fast,permission,seed,trials)
        if not result:
            continue
        counts=Counter(dict(result))
        coverage=sum(counts[t] for t in (7,8,9,10))/(4*trials)
        output[key]=dict(name=main[key]["card_name"],trigger=trigger,trials=trials,
                         coverage=coverage,windows=[dict(turn=t,share=counts[t]/trials) for t in THROUGH],
                         natural=counts["natural"]/trials,top=counts["top"]/trials,
                         fromExile=counts["exile"]/trials,attacks=bool(permission),
                         earlier=counts["hand"]/trials,same=counts["same"]/trials,
                         sources=[dict(name=main[k]["card_name"],share=counts[k]/trials)
                                  for k in sorted(targets)])
    return output
