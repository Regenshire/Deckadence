"""Paid ways to put a verified entry-trigger pair into play from the library.

Keep the same physical opening slots as finish_pace. Each attempt needs
both targets still in the library. A reveal, a discard copy and a graveyard
return describe alternatives to drawing the pair, never extra wins.
"""
from collections import Counter
from functools import lru_cache
import re
from typing import NamedTuple

from . import evoke_support as paid, mana_base as mb, stack_finish as sf, trigger_clock as clock


class Package(NamedTuple):
    source: str
    payoff: str
    exile: str
    remaining: int
    command: bool
    cost: sf.Spell


def detect(cards,plans):
    """A creature reveal with three opponents. Verify the hits in each deal."""
    if not plans:
        return ()
    library=[c for c in cards if c["role"]=="main"]
    creatures=Counter()
    exilers=set()
    for c in library:
        line,rule,_=mb._front(c)
        if "creature" in line.split():
            creatures[c["oracleId"]]+=c["quantity"]
            if "when this creature enters, exile all cards from your library." in rule:
                exilers.add(c["oracleId"])
    if not exilers:
        return ()
    found=[]
    for c in cards:
        line,rule,raw=mb._front(c)
        reveal=re.search(r"(?m)^when ([^.\n]+?) enters, reveal cards from the top of your library until "
                         r"you reveal x creature cards, where x is the number of opponents you have\. "
                         r"put those creature cards onto the battlefield, then shuffle\.",rule)
        name=c["card_name"].lower()
        if ("creature" not in line.split() or not reveal or
                reveal[1] not in (name,name.split(",")[0],"this creature")):
            continue
        key=c["oracleId"]
        price=mb.cost(raw)
        leader=c["role"] in ("commander","partner")
        left=sum(creatures.values())-int(not leader)
        if (not price or left<2 or not leader and creatures[key]!=1
                or "as an additional cost" in rule or "cast this spell only" in rule):
            continue
        for p in plans:
            if (p.exile in exilers and creatures[p.payoff]==creatures[p.exile]==1
                    and key not in (p.exile,p.payoff)):
                found.append(Package(key,p.payoff,p.exile,left,leader,sf.Spell(price,line)))
    return tuple(sorted(found))


def _mode(line,text,legend):
    """Support explicit, unconditional destinations. No implied discard."""
    if line in ("sorcery","instant") and text=="draw two cards, then discard two cards.":
        return "loot"
    if line in ("sorcery","instant") and text=="draw two cards, then discard two cards. untap up to three lands.":
        return "untap"
    if line in ("sorcery","instant") and text=="search your library for a card, put that card into your graveyard, then shuffle.":
        return "bury"
    if line in ("sorcery","instant","instant — arcane","enchantment") and (
            text.startswith("return the top creature card of your graveyard to the battlefield.") or
            text.startswith("put target creature card from a graveyard onto the battlefield under your control.") or
            line=="enchantment" and "when this enchantment enters, if it's on the battlefield," in text and
            "put target creature card from a graveyard onto the battlefield under your control and attach this enchantment to it." in text or
            legend and text.startswith("return target legendary creature card from your graveyard to the battlefield.")):
        if not re.search(r"as an additional cost|only if|unless |mana value (?:\d|x) or less",text):
            return "return"
    if line=="artifact" and text=="discard your hand, sacrifice this artifact: add three mana of any one color. activate only as an instant.":
        return "hand"
    if (line.split(" — ")[0]=="artifact" and text.startswith("{t}, discard a card: ") or
            line=="sorcery" and text.startswith("target player reveals their hand. you choose a nonland card from it. that player discards that card.")):
        return "discard"
    return ""


def _support(cards,p):
    copy=None
    actions={}
    for c in cards:
        key=c["oracleId"]
        line,rule,raw=mb._front(c)
        price=mb.cost(raw)
        if not price or key in p[:3]:
            continue
        if c["role"] in ("commander","partner") and not p.command:
            m=re.match(r"^whenever you discard a creature card, you may pay ((?:\{[\dwubrg]+\})+)\. "
                       r"if you do, create a tapped token that's a copy of that card,",rule)
            if m and (fee:=mb.cost(m[1].upper())) and "as an additional cost" not in rule:
                copy=(key,sf.Spell(price,line),sf.Spell(fee,"ability"))
        if c["role"]=="main" and not p.command and (mode:=_mode(line,rule,"legendary" in p.cost.line)):
            actions[key]=(mode,sf.Spell(price,line))
    return copy,tuple(sorted((k,a) for k,a in actions.items() if copy or a[0] in ("bury","return")))


@lru_cache(maxsize=8)
def _draws(size,nlands):
    """Decode the existing mulligan and draw masks through turn seven."""
    hands=mb._hands(size,nlands)
    seen=[[] for _ in range(mb.TRIALS)]
    for t,slots in enumerate(hands):
        for i,bits in enumerate(slots):
            fresh=bits if not t else bits & ~hands[t-1][i]
            while fresh:
                bit=fresh & -fresh
                seen[bit.bit_length()-1].append(i)
                fresh-=bit
    return tuple(tuple(row) for row in seen)


def _options(p,held,copy,actions,leader):
    if p.command or p.source in held:
        yield "cast",(p.cost,),{p.source}
        if not copy:
            return
        _,commander,fee=copy
        setup=() if leader else (commander,)
        for k in sorted(held & actions.keys()):
            kind,cost=actions[k]
            if kind=="hand":
                # The whole hand goes away. The discard itself makes
                # three mana of a single color to fund the trigger.
                if any(sf._fits((paid.Source(m),)*3,(fee,)) for m in (1,2,4,8,16)):
                    yield "hand",setup+(cost,),{k,p.source}
            elif kind=="discard":
                yield "copy",setup+(cost,fee),{k,p.source}
    elif not p.command:
        # Put the source into the graveyard and immediately return it.
        for a in sorted(held & actions.keys()):
            if actions[a][0]!="bury":
                continue
            for b in sorted(held & actions.keys()):
                if actions[b][0]=="return":
                    yield "return",(actions[a][1],actions[b][1]),{a,b}


def _loot(t,p,held,pool,copy,actions,leader):
    """Return True for a funded discard, False if it drew a needed target.

    Commit before seeing the two draws. Assume neither new card is a
    protection spell. With one discard left no response is guaranteed.
    """
    if not copy or not leader or p.source not in held:
        return
    for k in sorted(held & actions.keys()):
        kind,cost=actions[k]
        if kind not in ("loot","untap"):
            continue
        if kind=="untap":
            # Pay from at most three untapped lands, then untap those
            # lands before the discard trigger resolves. No rock untaps.
            prices=(cost,copy[2])
            if any(b.cost[0]>3 or clock._payment(t.ready,t.lands,(),(),*b) is None for b in prices):
                continue
        elif not sf._fits(pool,(cost,copy[2])):
            continue
        return not {p.payoff,p.exile}.intersection(t.pile[-2:])


def _lookup(t,p,held,pool,actions,searches):
    """Take a distinct paid search on an earlier turn, with a real target."""
    modes={actions[k][0] for k in held & actions.keys()}
    wants=set()
    if "bury" in modes and p.source in t.pile:
        wants={k for k,(mode,_) in actions.items() if mode=="return"}
    if "return" in modes and p.source in t.pile:
        wants.update(k for k,(mode,_) in actions.items() if mode=="bury")
    if p.source in t.pile:
        wants.add(p.source)
    elif not modes.intersection(("discard","hand","loot","untap")):
        wants.update(k for k,(mode,_) in actions.items() if mode in ("discard","hand","loot","untap"))
    choices=[]
    for k in held & searches.keys():
        for q in searches[k]:
            if q.target not in wants or q.target not in t.pile or not sf._fits(pool,(q.price,)):
                continue
            mode=actions.get(q.target,("",))[0]
            # A tutor for a return effect is useful only with a graveyard
            # source in hand. Prefer that complete line to a six-mana spell.
            choices.append((mode!="",mode=="hand",-q.wait,-q.price.cost[0],k,q))
    if not choices:
        return False
    *_,k,q=max(choices)
    t.hand.remove(k)
    t.pile.remove(q.target)
    t.rng.shuffle(t.pile)
    (t.pile if q.wait else t.hand).append(q.target)
    return True


def _found(pile,creatures,p):
    """The first three creatures enter together. Extra bodies can displace either trigger."""
    hits=[]
    for k in reversed(pile):
        if k in creatures:
            hits.append(k)
            if len(hits)==3:
                break
    return p.payoff in hits and p.exile in hits


@lru_cache(maxsize=32)
def _play(p,copy,action_rows,positions,creatures,nlands,land_rows,tool_rows,guards_rows,blue,search_rows,fast_rows,seed):
    lands,tools,actions=dict(land_rows),dict(tool_rows),dict(action_rows)
    guards,searches,fast=dict(guards_rows),dict(search_rows),dict(fast_rows)
    queries={q:clock.top._search(lands,q) for q in {l.search for l in lands.values() if l.search}}
    priority=guards.keys() | searches.keys() | tools.keys() | fast.keys()
    keep={p.source}|actions.keys()
    counts=Counter()
    for trial,indices in enumerate(_draws(len(positions),nlands)):
        opening=[positions[i] for i in indices]
        if p.exile in opening[:8] or p.payoff in opening[:8]:
            continue
        if not p.command and not (set(opening) & (keep|searches.keys())) and not queries:
            continue
        t=clock.Table(positions,lands,tools,queries,seed+trial)
        t.hand=opening[:7]
        t.pile=list(positions)
        for k in opening:
            t.pile.remove(k)
        # A reveal can look past the fourteenth card. Shuffle the unknown tail.
        t.rng.shuffle(t.pile)
        t.pile.extend(reversed(opening[7:]))
        leader=looked=False
        for turn in range(1,8):
            t.start(copy[1].cost if copy and not leader else p.cost.cost)
            if p.payoff not in t.pile or p.exile not in t.pile:
                break
            held=set(t.hand)
            if not p.command and p.source not in held and p.source not in t.pile:
                break
            pool=paid.field(t)
            attempt=None
            for method,bills,reserve in _options(p,held,copy,actions,leader):
                for active,used in sf._pools(pool,held,fast):
                    if sf._fits(active,bills):
                        # A full-hand discard leaves no card to answer with.
                        guarded=method!="hand" and bool(sf._guard(
                            held,reserve|set(used),guards,blue,bills,active,leader))
                        attempt=method,guarded
                        break
                if attempt:
                    break
            loot=None
            if not attempt:
                loot=_loot(t,p,held,pool,copy,actions,leader)
                if loot is False:
                    break
                if loot:
                    attempt="copy",False
            if attempt:
                method,guarded=attempt
                bit=1<<trial
                # Decisions above know which cards remain but not their order.
                # A graveyard tutor shuffles before the return. A loot action
                # already removed its two draws, regardless of the reveal.
                if method=="return":
                    t.pile.remove(p.source)
                    t.rng.shuffle(t.pile)
                elif loot:
                    del t.pile[-2:]
                if not _found(t.pile,creatures,p):
                    counts[turn,"miss"]|=bit
                    break
                counts[turn,method]|=bit
                if guarded:
                    counts[turn,"guard"]|=bit
                if looked or method=="return":
                    counts[turn,"searched"]|=bit
                break
            if turn==7:
                break
            if searches and _lookup(t,p,held,pool,actions,searches):
                looked=True
            elif copy and not leader and sf._fits(pool,(copy[1],)):
                leader=True
            else:
                t.prepare_one()
            sf._cleanup(t,keep,priority,blue)
    return tuple(counts.items())


def study(cards,packages,flags,terms,slots,nlands,seed=492031):
    """Return per-turn event masks, without growing any caller's deck."""
    if not packages:
        return ()
    names={c["oracleId"]:c["card_name"] for c in cards}
    main={c["oracleId"]:c for c in cards if c["role"]=="main"}
    positions=tuple(k for i,k in sorted((i,k) for k,rows in slots.items() for i in rows))
    results=[]
    for p in packages:
        copy,actions=_support(cards,p)
        targets={p.source}|dict(actions).keys()
        _,lands,tools,_,_,guards,blue,search,fast=sf._setup(cards,(),flags,terms,targets & main.keys())
        # A library-to-battlefield search is not a card in hand.
        search=tuple((k,choices) for k,choices in search if "onto the battlefield" not in mb._front(main[k])[1])
        creatures=frozenset(k for k,c in main.items() if "creature" in mb._front(c)[0].split())
        events=_play(p,copy,actions,positions,creatures,nlands,lands,tools,guards,blue,search,fast,seed)
        row=dict(source=names[p.source],exile=names[p.exile],payoff=names[p.payoff],
                 remaining=p.remaining,command=p.command,leader=names[copy[0]] if copy else None,
                 outlets=[names[k] for k,(mode,_) in actions if mode in ("hand","discard","loot","untap")],
                 returns=[names[k] for k,(mode,_) in actions if mode=="return"])
        results.append((row,events))
    return results


def window(study,turn):
    done=answered=natural=0
    rows=[]
    for row,events in study:
        counts=Counter()
        for (t,kind),mask in events:
            if t<=turn:
                counts[kind]|=mask
        hit=counts["cast"]|counts["hand"]|counts["copy"]|counts["return"]
        done|=hit
        answered|=counts["guard"]
        natural|=hit & ~counts["searched"]
        rate=lambda mask:mask.bit_count()/mb.TRIALS
        by_method={key:rate(counts[key]) for key in ("cast","hand","copy","return")}
        rows.append(dict(**row,share=rate(hit),miss=rate(counts["miss"]),methods=by_method))
    return done,natural,answered,rows
