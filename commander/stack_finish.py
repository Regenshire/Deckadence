"""Same-main-phase costs and a physical replay for library-emptying finishes.

Only follow catalog lines with both spells in hand, a complete stated bill
and a recognised empty-library payoff. Never infer a win from milling alone.
"""
from collections import Counter
from functools import lru_cache
from itertools import combinations
import re
from typing import NamedTuple

from . import competitive, evoke_support as paid, mana_base as mb, trigger_clock as clock

TRIALS=2048
_WINDOWS=(3,5,7)


class Spell(NamedTuple):
    cost: tuple
    line: str


class Route(NamedTuple):
    payoff: str
    exile: str
    price: tuple
    code: str


def routes(snapshot,observed,main):
    # Respect matching, zone, copy count and singleton rules used by the
    # scorer. A recorded two-card line is necessary but not sufficient.
    eligible={p["parts"] for p in observed["lines"] if p["kind"]=="Direct finish"}
    if not eligible:
        return ()
    matched={}
    for row in snapshot["combos"].get("included",()):
        pieces=row.get("pieces") or ()
        if len(pieces)!=2 or any(p.get("zones")!=["H"] or p.get("states") for p in pieces):
            continue
        ids=frozenset(p["oracleId"] for p in pieces)
        if len(ids)!=2 or ids not in eligible or not ids<=main.keys():
            continue
        results={r.lower() for r in row.get("results",())}
        if "win the game" not in results:
            continue
        if row.get("extraSpell") or tuple(row.get("prerequisites") or ()) not in (
                (),("No two cards in library share a name.",)):
            continue
        code=row.get("mana") or ""
        quote=mb.cost(code)
        if not quote or not 1<=quote[0]<=7:
            continue
        for key in sorted(ids):
            line,rule,raw=mb._front(main[key])
            if ("creature" not in line.split() or "when this creature enters" not in rule or
                    "greater than or equal to the number of cards in your library, you win the game" not in rule):
                continue
            other=next(k for k in ids if k!=key)
            _,effect,removal=mb._front(main[other])
            # Some verified singleton lines list only the win as the
            # result. Require both the repeat instruction and its guard.
            repeat="two cards with the same name" in effect
            if repeat and not (row.get("prerequisites") and "repeat this process" in effect):
                continue
            if ("exile" not in effect or "library" not in effect or
                    "as an additional cost" in rule+effect or
                    not repeat and "exile your library" not in results):
                continue
            if mb.cost(raw+removal)==quote:
                matched[ids]=Route(key,other,quote,code)
    return tuple(sorted(matched.values()))


def joint_payment(lands,rocks,cards,slots,plans):
    """Return the deals that can pay for both spells on the same turn.

    Exclude the finishing cards from the pool of mana setup cards. Only
    use permissions shared by both spells for this conservative estimate.
    The replay below assigns type-restricted sources to individual spells.
    """
    @lru_cache(None)
    def prepare(locked):
        solve,permits=mb._solver(slots,lands,rocks,cards=cards,locked=locked)
        legal=mb._permissions(rocks,0,"")
        allowed=tuple((i,() if rocks[i][1] in locked else modes) for i,modes in legal)
        return solve,allowed,permits("")

    @lru_cache(None)
    def payable(locked,turn):
        solve,allowed,outputs=prepare(locked)
        return solve(plans[locked],None,allowed,False,outputs,turn)[2]
    return payable


@lru_cache(maxsize=16384)
def _fits(pool,bills):
    """Match sources to spell-specific symbols, including generic costs.

    Checking one spell greedily can strand the second spell's only legal
    colored source. Find augmenting paths over all the costs at once.
    """
    if sum(b.cost[0] for b in bills)>len(pool):
        return False
    options=[]
    for price,line in bills:
        outputs=[s.mask | (s.bonus if s.bonus and paid._accepts(line,s.restrict) else 0) for s in pool]
        for pip in price[1]+(mb.ANY,)*(price[0]-len(price[1])):
            usable=tuple(j for j,m in enumerate(outputs) if m&pip)
            if not usable:
                return False
            options.append(usable)
    owners={}
    def assign(allowed,visited):
        for j in allowed:
            if j in visited:
                continue
            visited.add(j)
            if j not in owners or assign(owners[j],visited):
                owners[j]=allowed
                return True
        return False
    return all(assign(row,set()) for row in sorted(options,key=len))


def _counter(text):
    """One opposing blue, mana-value-two instant countering our spell."""
    if not re.search(r"(?:^|\n|• )counter target (?:blue |noncreature |instant or sorcery )?spell\.",text):
        if "you may choose new targets for target spell or ability." not in text:
            return ""
    if re.search(r"as an additional cost|cast this spell only|unless |only if",text):
        return ""
    if "if you control a commander, you may cast this spell without paying its mana cost." in text:
        return "leader"
    if re.search(r"(?m)^you may pay 1 life and exile a blue card from your hand rather than pay this spell's mana cost\.",text):
        return "pitch"
    return "paid"


def _guard(hand,protected,guards,blue,bills,pool,leader):
    """Exclude the two pieces, search and any consumed mana cards."""
    ready=hand-protected
    for k in sorted(ready & guards.keys()):
        mode,bill=guards[k]
        if mode=="leader" and leader:
            return "commander"
        if mode=="pitch" and (ready & blue)-{k}:
            return "pitch"
        if _fits(pool,bills+(bill,)):
            return "mana"
    return ""


class Search(NamedTuple):
    target: str
    price: Spell
    wait: int


def _searches(main,targets,flags,terms):
    searches={}
    for key in sorted(set(flags.get("tutor",()))&main.keys()-targets):
        choices=[]
        for k in sorted(targets):
            if not competitive._tutor(main[key],main[k],False):
                continue
            action=terms(main[key],main[k])
            if not action:
                continue
            code,line,delay=action
            price=mb.cost(code)
            if price and price[0]<=7:
                choices.append(Search(k,Spell(price,line),delay))
        if choices:
            searches[key]=tuple(choices)
    return searches


def _burst(line,text,price):
    """Free one-use sources or one paid ritual in the finishing phase."""
    if price[0]==0 and text=="{t}, sacrifice this artifact: add one mana of any color.":
        return None,(31,)
    if (m:=re.search(r"(?m)^exile this card from your hand: add \{([wubrg])\}\.",text)):
        return None,(mb.mask(m[1].upper()),)
    # Credit only printed output, with no threshold or graveyard bonus.
    if line in ("instant","sorcery") and "as an additional cost" not in text:
        m=re.match(r"^add ((?:\{[wubrgc]\})+)(?:\.|, then add )",text)
        if m and len(m[1])//3>price[0]:
            return Spell(price,line),tuple(mb.mask(p) for p in m[1].upper()[1::3])


def _pools(pool,hand,fast):
    free=sorted(k for k in hand & fast.keys() if not fast[k][0])
    rituals=sorted(k for k in hand & fast.keys() if fast[k][0])
    for n in range(len(free)+1):
        for used in combinations(free,n):
            current=pool+tuple(paid.Source(m) for k in used for m in fast[k][1])
            yield current,used
            for k in rituals:
                fee,output=fast[k]
                left=paid.pay(current,*fee)
                if left is not None:
                    yield left+tuple(paid.Source(m) for m in output),used+(k,)


def _setup(cards,plans,flags,terms,extra_targets=()):
    main={c["oracleId"]:c for c in cards if c["role"]=="main"}
    slots=tuple(sorted(c["oracleId"] for c in cards if c["role"]=="main" for _ in range(c["quantity"])))
    if len(slots) not in (98,99):
        raise ValueError("unexpected library size")
    targets={k for r in plans for k in (r.payoff,r.exile)} | set(extra_targets)
    search=_searches(main,targets,flags,terms)
    lands={}
    _,rocks,_,_=mb._inputs(cards,land_index=lands)
    setup=clock._tools(cards,rocks,(7,()),"","")
    tools={}
    leaders=[]
    spells={}
    guards={}
    blue=set()
    fast={}
    for c in cards:
        key=c["oracleId"]
        line,text,code=mb._front(c)
        price=mb.cost(code)
        if not price:
            continue
        bill=Spell(price,line)
        if c["role"]!="main":
            if "creature" in line.split() and "as an additional cost" not in text:
                leaders.append(bill)
            continue
        if "U" in ((c.get("faces_json") or [c])[0].get("colors") or ()):
            blue.add(key)
        if key in targets:
            spells[key]=bill
        elif key in search:
            continue
        elif "instant" in line.split() and (mode:=_counter(text)):
            guards[key]=(mode,bill)
        elif key in setup and setup[key].kind=="mana" and "doesn't untap" not in text:
            tools[key]=setup[key]
        elif burst:=_burst(line,text,price):
            fast[key]=burst
    return (slots,tuple(sorted(lands.items())),tuple(sorted(tools.items())),tuple(sorted(leaders)),
            tuple(sorted(spells.items())),tuple(sorted(guards.items())),frozenset(blue),
            tuple(sorted(search.items())),tuple(sorted(fast.items())))


def _ready(hand,pool,leader,plans,spells,guards,blue,searches,fast,pile):
    """Cast both spells from hand, optionally buying the missing one now."""
    for r in plans:
        both={r.payoff,r.exile}
        missing=both-hand
        if len(missing)>1:
            continue
        options=([(None,())] if not missing else [
            (key,(q.price,)) for key in sorted(hand & searches.keys())
            for q in searches[key] if q.target in missing and not q.wait and q.target in pile])
        for key,fees in options:
            costs=fees+(spells[r.payoff],spells[r.exile])
            # A one-shot source in hand can be spent at most once and cannot
            # be exiled to pay for an answer after it has been used.
            for active,used in _pools(pool,hand,fast):
                if _fits(active,costs):
                    reserved=both|{key}|set(used)
                    answer=_guard(hand,reserved,guards,blue,costs,active,leader)
                    yield r,key,answer
                    if answer:
                        return


def _prepare(t,hand,pool,plans,leader,leaders,guards,searches,fetched):
    """One setup action per prior turn. A top search replaces the next draw."""
    need_leader=not leader and any(guards[k][0]=="leader" for k in hand & guards.keys())
    candidates=[]
    held=hand & searches.keys()
    if held:
        complete=min((r.price[0] for r in plans if {r.exile,r.payoff}<=hand),default=99)
        for key in held:
            for q in searches[key]:
                if q.target in hand or q.target not in t.pile or not _fits(pool,(q.price,)):
                    continue
                for r in plans:
                    if q.target not in (r.exile,r.payoff) or r.price[0]>=complete:
                        continue
                    other=r.exile if q.target==r.payoff else r.payoff
                    # Prefer the cheaper complete route. With two searches
                    # require a distinct tutor that can find the partner.
                    extra=0
                    if other not in hand:
                        extra=min((u.price.cost[0] for k in held-{key} for u in searches[k]
                                   if u.target==other and other in t.pile),default=None)
                        if extra is None:
                            continue
                    total=r.price[0]+q.price.cost[0]+extra
                    candidates.append((other in hand,-total,-r.price[0],-q.wait,key,q))
    if candidates:
        *_,key,q=max(candidates)
        t.hand.remove(key)
        t.pile.remove(q.target)
        t.rng.shuffle(t.pile)
        fetched[q.target]="top" if q.wait else "hand"
        (t.pile if q.wait else t.hand).append(q.target)
        return leader
    if need_leader and any(_fits(pool,(b,)) for b in leaders):
        return True
    t.prepare_one()
    return leader


def _cleanup(t,protected,priority,blue):
    while len(t.hand)>7:
        key=min(t.hand,key=lambda k:(k in protected,k in priority,k in t.lands,k in blue))
        t.hand.remove(key)
        if key in t.lands:
            t.grave.append(key)


@lru_cache(maxsize=96)
def _play(plans,slots,land_rows,tool_rows,leaders,spell_rows,guard_rows,blue,search_rows,fast_rows,seed,trials):
    lands,tools,spells=dict(land_rows),dict(tool_rows),dict(spell_rows)
    guards,searches,fast=dict(guard_rows),dict(search_rows),dict(fast_rows)
    queries={q:clock.top._search(lands,q) for q in {l.search for l in lands.values() if l.search}}
    goals=set(spells)
    priority=guards.keys() | searches.keys() | tools.keys() | fast.keys()
    price=min(r.price for r in plans)
    count=Counter()
    for trial in range(trials):
        t=clock.Table(slots,lands,tools,queries,seed+trial)
        leader=False
        fetched={}
        for turn in range(1,8):
            t.start(price)
            hand=set(t.hand)
            pool=paid.field(t)
            attempt=None
            if hand & goals:
                for choice in _ready(hand,pool,leader,plans,spells,guards,blue,searches,fast,t.pile):
                    attempt=choice
                    if choice[2]:
                        break
            if attempt:
                r,key,answer=attempt
                path={fetched.get(k) for k in (r.payoff,r.exile)}-{None}
                style="same" if key else ("top" if "top" in path else "prior" if path else "natural")
                for through in _WINDOWS:
                    if turn<=through:
                        count[through,"cast"]+=1
                        count[through,style]+=1
                        count[through,r]+=1
                        if answer:
                            count[through,"guard"]+=1
                            count[through,answer]+=1
                break
            if turn<7:
                leader=_prepare(t,hand,pool,plans,leader,leaders,guards,searches,fetched)
                _cleanup(t,goals,priority,blue)
    return tuple(count.items())


def replay(cards,plans,flags,terms,*,seed=240619,trials=TRIALS):
    if not plans:
        return
    args=_setup(cards,plans,flags,terms)
    events=Counter(dict(_play(plans,*args,seed,trials)))
    names={c["oracleId"]:c["card_name"] for c in cards}
    keys=("cast","natural","top","prior","same","guard","pitch","commander","mana")
    return dict(trials=trials,
        windows=[dict(turn=t,**{k:events[t,k]/trials for k in keys}) for t in _WINDOWS],
        pairs=[dict(payoff=names[r.payoff],exile=names[r.exile],cost=r.code,
                    share=events[7,r]/trials) for r in plans])
