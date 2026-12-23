"""Which fast starts can actually advance a way to finish?

Use the mana model's physical deals. A drawn piece or a payable search is
progress only if that route's individual costs are plausible in the same
deal. Separate-turn payments are a feasibility screen, not a play sequence.
"""
from collections import defaultdict
from functools import lru_cache
import re

from . import competitive, draw_pressure, engine_routes, library_entry, mana_base as mb, stack_finish, treasure_clock, win_outlets


def _plans(snapshot, observed, main, leaders):
    """Each option is a tuple of requirements. Alternatives occupy one role."""
    for leader in leaders:
        # The leader must supply both the recurring draw and the payoff.
        # Merely watching a draw, or drawing once on entry, is insufficient.
        effect=draw_pressure.payoff(leader)
        if (effect and effect.kind in ("life","damage") and effect.side=="opponent"
                and not effect.payment and "at the beginning of each player's draw step, that player draws an additional card."
                in draw_pressure.front(leader)):
            yield "Extra draws damage opponents", ((leader["oracleId"],),)
    for path in observed["lines"]:
        parts=tuple((k,) for k in sorted(path["parts"]))
        sinks=tuple(sorted(path["converters"]-path["parts"]))
        # Artifact chains search the library themselves. Drawing their
        # terminal artifact is not progress toward making Treasures.
        if sinks and not path["kind"].startswith("Artifact chain"):
            parts+= (sinks,)
        yield path["kind"], parts

    if observed["roles"]["attacks"]:
        for leader in leaders:
            if competitive._combat([leader],list(main.values())):
                yield "Repeated attacks", ((leader["oracleId"],),tuple(sorted(observed["roles"]["attacks"])))

    for leader in leaders:
        if route:=engine_routes.cast_package(leader,main):
            yield route[0], ((leader["oracleId"],),tuple(sorted(route[1])),tuple(sorted(route[2])))

    for line in snapshot["combos"].get("included",()):
        pieces=line.get("pieces") or ()
        ids=tuple(sorted(p["oracleId"] for p in pieces))
        # Do not pool unrelated pieces from different lines with one outlet.
        for name,first,second,_,_ in win_outlets._matches(line,leaders,main):
            if name==win_outlets.RECOVER:
                continue  # represented by its underlying death-trigger line
            yield name, tuple((k,) for k in ids)+(tuple(sorted(second)),)
        if len(ids)==3 and all(k in main for k in ids):
            route=engine_routes.permanent_loop(line,main)
            if route:
                yield route[0], tuple((k,) for k in ids)


def _available(groups):
    """Match distinct physical draws to requirements, in parallel for all deals.

    States contain the hands that can fill a subset. Updating from a
    snapshot prevents a versatile tutor from also filling a second role.
    """
    by_source=defaultdict(list)
    for i,group in enumerate(groups):
        for key,bits in group.items():
            if bits:
                by_source[key].append((1<<i,bits))
    states={0:mb.FULL}
    for options in by_source.values():
        for subset,seen in tuple(states.items()):
            for role,bits in options:
                if not subset&role and (hit:=seen&bits):
                    states[subset|role]=states.get(subset|role,0)|hit
    return states.get((1<<len(groups))-1,0)


def _search_price(c,target):
    """Direct lookup only. Reserve X, transmute, printed activation and delay."""
    line,rule,code=mb._front(c)
    if "transmute {" in rule:
        m=re.search(r"transmute ((?:\{[\w/]+\})+)",rule)
        return (m[1].upper(),"ability",0) if m else None
    if "{X}" in code:
        value=target.get("mana_value")
        if not isinstance(value,(int,float)) or not 0<=value<=7:
            return
        code=code.replace("{X}","{"+str(int(value))+"}")
    if "sacrifice a creature" in rule or "you lose the game" in rule:
        return  # no spare body or next upkeep payment is assumed
    if (activation:=re.search(r"(?m)^([^\n:]+): (?:you may )?search your library",rule)):
        cost=activation[1]
        if re.fullmatch(r"[−-]\d+",cost):
            pass  # starting loyalty verified by the direct search check
        elif re.fullmatch(r"\{\d+\}, \{t\}, remove a wish counter from this artifact",cost):
            code+=cost.split(",")[0]
            line="ability"  # do not use artifact-only mana for a generic activation
        else:
            return
    delay=int("on top" in rule)
    return code,line,delay


def _exchange(c):
    """Two successive loyalty activations, with an actual card to discard."""
    if "planeswalker" not in mb._front(c)[0].split() or not str(c.get("loyalty")).isdigit():
        return False
    t=mb._front(c)[1]
    gain=re.search(r"(?m)^\+(\d+): discard (?:up to )?(?:a|one|two|three) cards?, then draw",t)
    use=re.search(r"(?m)^[−-](\d+): sacrifice an artifact\. if you do, return target artifact card from your graveyard to the battlefield\.",t)
    return bool(gain and use and 0<int(c["loyalty"]) and int(c["loyalty"])+int(gain[1])>=int(use[1]))


def _exchange_artifact(c):
    line,rule,code=mb._front(c)
    # Avoid graveyard restrictions on creatures, unstable fodder, self-
    # sacrifices and X costs. This option only replaces a permanent cost.
    return ("artifact" in line.split() and not {"creature","land"}.intersection(line.split())
            and "{X}" not in code and "as an additional cost" not in rule
            and "sacrifice it unless" not in rule and "sacrifice it at" not in rule)


def _measure(cards,plans,flags,ready,turns=(5,7),*,session=None,joint=(),entries=()):
    by_id={c["oracleId"]:c for c in cards}
    main={k:c for k,c in by_id.items() if c["role"]=="main"}
    size=sum(c["quantity"] for c in cards if c["role"]=="main")
    if session and "deals" in session:
        lands,rocks,index,(solve,permits)=session["deals"]
    else:
        index={}
        lands,rocks,_,_=mb._inputs(cards,land_index=index)
        solve,permits=mb._solver(size,lands,rocks,cards=cards)
    hands=mb._hands(size,len(lands))
    combined={frozenset((r.payoff,r.exile)):r.price for r in joint}
    pay_pair=stack_finish.joint_payment(lands,rocks,cards,size,combined) if combined else None
    slots=defaultdict(list)
    for i,c in mb._nonland_slots(cards,lands,rocks):
        slots[c["oracleId"]].append(i)
    # Multiple printings can occupy separate rows with the same Oracle ID.
    # Match the complete source multiset used by the mana solver.
    land_slots=sorted((index[c["oracleId"]],c["oracleId"]) for c in cards
                      if c["role"]=="main" and c["oracleId"] in index for _ in range(c["quantity"]))
    if len(land_slots)!=len(lands):
        raise ValueError("land positions")
    for i,(_,key) in enumerate(land_slots):
        slots[key].append(i)
    if sum(map(len,slots.values()))!=size:
        raise ValueError("nonland positions")

    try:
        treasure=treasure_clock.study(cards,plans,slots,index)
    except (KeyError, TypeError, ValueError, IndexError, AttributeError, ArithmeticError):
        treasure=()  # ordinary draws and tutors remain available
    study=()
    if entries:
        try:
            study=library_entry.study(cards,entries,flags,_search_price,slots,len(lands))
        except (KeyError, TypeError, ValueError, IndexError, AttributeError, ArithmeticError):
            pass  # keep the original payment checks on incomplete evidence

    @lru_cache(None)
    def payment(key,code,line,turn):
        price=mb.cost(code)
        if not price or price[0]>7 or turn<=0:
            return 0
        if not price[0]:
            return mb.FULL
        allowed=mb._permissions(rocks,by_id[key].get("mana_value"),line)
        return solve(price,key,allowed,"legendary" in line.split(),permits(line),turn)[2]

    @lru_cache(None)
    def cost(key,turn):
        c=by_id[key]
        line,_,code=mb._front(c)
        if "land" in line.split():
            return mb.FULL
        if mb._land_back(c):
            return 0  # the spell cannot also supply its own land drop
        # X damage outlets in a verified mana loop can spend the generated
        # mana. An uncastable zero-toughness body is never a free threat.
        if "{X}" in code and win_outlets._damage(c):
            return mb.FULL
        return payment(key,code,line,turn)

    searches=sorted(set(flags.get("tutor",()))&main.keys())
    @lru_cache(None)
    def tutors(key):
        options=[]
        for k in searches:
            if not competitive._tutor(main[k],main[key],False):
                continue
            if (terms:=_search_price(main[k],main[key])):
                options.append((k,*terms))
        return options

    @lru_cache(None)
    def reach(key,turn):
        direct={}
        search={}
        funded=cost(key,turn)
        for i in slots[key]:
            direct[i]=hands[turn][i]&funded
        for k,code,line,delay in tutors(key):
            mask=funded&payment(k,code,line,turn-delay)
            for i in slots[k]:
                search[i]=mask&hands[turn-delay][i]
        return funded,direct,search

    def union(values):
        hit=0
        for v in values:
            hit|=v
        return hit

    exchange=[k for k,c in by_id.items() if k not in main and _exchange(c)]
    artifacts={k for k,c in main.items() if exchange and _exchange_artifact(c)}

    def recover(groups,prices,leaders,turn):
        # One spare permanent on the previous turn, then the planeswalker
        # and discard, then the exchange. The spare cannot fill a line,
        # response or tutor slot, and the same activation cannot return two.
        if not artifacts or turn<3:
            return
        spare=artifacts-set(searches)-set(ready)-set().union(*groups)
        paid=union(cost(k,turn-2)&hands[turn-2][i] for k in spare for i in slots[k])
        feasible=leaders&paid&union(cost(k,turn-1) for k in exchange)
        for j,group in enumerate(groups):
            if len(group)!=1 or group[0] not in artifacts:
                continue
            usable=feasible&~prices[j]
            for h,bits in enumerate(prices):
                if h!=j:
                    usable&=bits
            drawn={i:usable&hands[turn-1][i] for i in slots[group[0]]}
            if enabled:=union(drawn.values()):
                yield j,drawn,enabled

    @lru_cache(None)
    def offered_slots(key,turn):
        # Count opportunities independently of whether they can be paid.
        # A tutor that is too late still occupies a draw in this denominator.
        sources=(key,)+tuple(k for k,*_ in tutors(key))
        return union(hands[turn][i] for k in sources for i in slots[k])

    def window(turn):
        natural=first=all_parts=answered=offered=0
        offers=defaultdict(int)
        payable=regular=engine=0
        rows={}
        for name,plan in plans:
            masks=[]
            direct=visible=0
            leaders=mb.FULL
            prices=[]
            groups=[]
            for group in plan:
                if any(k not in main for k in group):
                    leaders&=union(cost(k,turn) for k in group if k not in main)
                    continue
                seen=defaultdict(int)
                affordable=0
                for k in group:
                    visible|=offered_slots(k,turn)
                    funded,draws,search=reach(k,turn)
                    affordable|=funded
                    direct|=union(draws.values())
                    for i,bits in (*draws.items(),*search.items()):
                        seen[i]|=bits
                prices.append(affordable)
                groups.append(group)
                masks.append(seen)
            if not masks:
                # Allow one full rotation of draw steps. A commander is
                # available from the zone, outside the library sample.
                if name=="Extra draws damage opponents":
                    hit=cost(plan[0][0],turn-1)
                    engine|=hit
                continue
            possible=leaders
            for price in prices:
                possible&=price
            # Both spells must resolve in the same main phase. Do not
            # assign a single blue or black source to both payments.
            pieces=frozenset(k for group in plan for k in group)
            joint_due=name=="Direct finish" and pieces in combined
            if joint_due:
                possible&=pay_pair(pieces,turn)
            start=possible&union(bits for group in masks for bits in group.values())
            regular|=start
            complete=possible&_available(masks)
            natural|=possible&direct
            replies={i:hands[turn][i]&cost(k,turn) for k in ready if k in main for i in slots[k]}
            if complete and replies:
                answered|=possible&_available(masks+[replies])
            if exchange and not joint_due:
                for j,drawn,enabled in recover(groups,prices,leaders,turn):
                    alternative=masks[:j]+[drawn]+masks[j+1:]
                    possible|=enabled
                    start|=enabled
                    natural|=enabled
                    complete|=_available(alternative)
                    if replies:
                        answered|=_available(alternative+[replies])
            offers[name]|=visible|start
            offered|=visible|start
            first|=start
            all_parts|=complete
            hits=rows.setdefault(name,[0,0,0])
            payable|=possible
            hits[2]|=possible
            hits[0]|=start
            hits[1]|=complete

        share=lambda bits:bits.bit_count()/mb.TRIALS
        extra={}
        if study:
            # A paid alternative contributes only previously uncovered
            # deals, even if the hand also has a normal tutor or finish.
            hit,plain,reply,results=library_entry.window(study,turn)
            extra["libraryEntry"]=dict(lines=results,share=share(hit),
                                       added=share(hit&~all_parts),progress=share(hit&~first))
            visible=hit|union(mb.FULL if p.command else offered_slots(p.source,turn) for p in entries)
            offers["Direct finish"]|=visible
            offered|=visible
            first|=hit
            regular|=hit
            natural|=plain
            payable|=hit
            all_parts|=hit
            answered|=reply
            hits=rows["Direct finish"]
            for i in range(len(hits)):
                hits[i]|=hit
        if treasure:
            # Merge on deal identity before counting. A five-token search
            # is progress. Only the ready pair is an assembled loop.
            combined_search=defaultdict(int)
            for name,masks in treasure:
                found=treasure_clock.window(masks,turn)
                hit=found["loop"]
                start=found["five"]|hit
                visible=found["seen"]|start
                offers[name]|=visible
                offered|=visible
                hits=rows[name]
                hits[0]|=start
                hits[1]|=hit
                hits[2]|=start
                for key,bits in found.items():
                    combined_search[key]|=bits
            hit=combined_search["loop"]
            start=combined_search["five"]|hit
            combined_search["one"]&=~combined_search["cast"]
            combined_search["two"]&=~(combined_search["cast"]|combined_search["one"])
            report={k:share(combined_search[k]) for k in ("cast","one","two","crew","land","loop","five")}
            report.update(ordinary=share(all_parts),added=share(hit&~all_parts),progress=share(start&~first))
            extra["treasureSearch"]=report
            first|=start
            regular|=start
            natural|=combined_search["cast"]
            payable|=start
            all_parts|=hit
        return dict(**extra,turn=turn,seen=share(offered),drawDamage=share(engine),payable=share(payable),progress=share(first),direct=share(natural),search=share(first&~natural),
                    parts=share(all_parts),response=share(answered),exchange=share(first&~regular),
                    routes=[dict(name=n,seen=share(offers[n]),progress=share(a),parts=share(b),payable=share(c)) for n,(a,b,c) in sorted(rows.items())])
    return [window(turn) for turn in turns]


def measure(snapshot,observed,flags,*,session=None):
    """Compare library draws and the required payments for each line."""
    cards=snapshot["cards"]
    main={c["oracleId"]:c for c in cards if c["role"]=="main"}
    leaders=[c for c in cards if c["role"] in ("partner","commander")]
    plans=sorted(set(_plans(snapshot,observed,main,leaders)))
    if not plans:
        return []
    pairs=observed.get("joint")
    if pairs is None:
        pairs=stack_finish.routes(snapshot,observed,main)
    windows=_measure(cards,plans,flags,observed["roles"]["stack"],session=session,
                     joint=pairs,entries=observed.get("entries",()))
    if pairs:
        windows[-1]["combined"]=True
        # The separate turn-by-turn experiment is explanatory only.
        # Losing it must not discard the combined payment screen.
        try:
            windows[-1]["sameTurn"]=stack_finish.replay(cards,pairs,flags,_search_price)
        except (KeyError, TypeError, ValueError, IndexError, AttributeError, ArithmeticError):
            pass
    return windows


def constrain(competition,windows):
    """Route costs bound early credit, even for a single rare pip.

    Use the union when all paths were selected. If a separate package won,
    require its own payments. Do not charge twice for the same color risk.
    """
    if not competition or not windows:
        return
    last=windows[-1]
    selected=set(competition["routes"])
    rows={r["name"]:r for r in last["routes"]}
    if selected==set(rows):
        chosen=last
    elif len(selected)==1 and selected<=rows.keys():
        chosen=rows[next(iter(selected))]
    else:
        return
    # Do not use mana for an unrelated cheap line to qualify a card
    # drawn for an expensive line. The denominator is eligible draws,
    # not all starts, since early access already measures card density.
    if "seen" in chosen:
        visible=chosen["seen"]
        feasible=chosen["progress"]/visible if visible else 0.
        competition["fundedAccess"]=dict(seen=visible,progress=chosen["progress"])
    else:
        feasible=chosen["payable"]
    colors=competition["colorCoverage"]
    competition["routePayment"]=feasible
    if 0<=feasible<colors:
        competition["fraction"]=round(competition["fraction"]*feasible/colors,8)


def assess(windows,access,trigger,requirements,speed,finish):
    """Average opening pace with pace backed by pressure through turn seven."""
    # All candidates describe overlapping hands. Never add the rates.
    sources={"Library payoff":access}
    trigger=trigger or {}
    field={"station":"drain","typedTeam":"team","deploy":"productive"}.get(trigger.get("kind"))
    if field and field in trigger:
        sources["Commander pressure"]=trigger[field]
    if any("bySeven" in r for r in requirements.values()):
        sources["Delayed finish"]=max(r.get("bySeven",0) for r in requirements.values())
    if windows:
        if windows[-1].get("routes"):
            sources["Route progress"]=windows[-1]["progress"]
        if windows[-1].get("drawDamage"):
            sources["Extra draws damage opponents"]=windows[-1]["drawDamage"]
    best=max(sources,key=sources.get)
    coverage=max(0.,min(1.,sources[best]))
    pressure=speed-max(0.,speed-finish)*(1-coverage)
    adjusted=round((speed+pressure)/2,2)
    return dict(opening=speed,finish=finish,pressure=round(pressure,6),speed=adjusted,coverage=round(coverage,6),
                basis=best,sources={k:round(v,6) for k,v in sources.items()},windows=windows,
                trials=mb.TRIALS if windows else 0)
