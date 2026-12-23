"""Physical entry and attack windows for triggered commander resources.

The scoring window ends on turn seven. Turns eight and nine describe
deferred output. Only the first two resource triggers are compared.
"""
from collections import Counter
from functools import lru_cache
from random import Random
from typing import NamedTuple
import re

from . import mana_base as mb, mana_lands as ml, top_reveal as top
from .turn_finish import _paid
from . import station_draw

END=7
LATER=9
TRIALS=2048
_VISIT=("when this creature enters, you may put a commander you own from the command zone onto the battlefield. "
        "it gains haste. return it to the command zone at the beginning of the next end step.")
_DISCOUNT=re.compile(r"(?m)^([a-z]+) spells you cast cost \{([1-9])\} less to cast\.$")
_ALL=re.compile(r"(?m)^(?:other )?(?:creatures|([a-z]+)s) you control have haste\.$")
_ENTER=re.compile(r"(?m)^whenever a creature you control( with flying)? enters, it gains haste until end of turn\.$")
_KEYWORD=re.compile(r"(?m)^(?:[a-z ]+, )*haste(?:, [a-z ,]+)?$")


class Tool(NamedTuple):
    price: tuple
    kind: str
    output: tuple=()
    number: int=1
    land_to_hand: bool=False
    line: str=""


def _hasty(text,types,flying):
    # A static grant applies even after entry. An entry trigger must
    # already be present when the commander enters.
    if (m:=_ALL.search(text)) and (not m[1] or m[1] in types):
        return "static"
    if (m:=_ENTER.search(text)) and (not m[1] or flying):
        return "entry"
    return ""


def _tools(cards,rocks,price,line,text):
    by_id={c["oracleId"]:c for c in cards if c["role"]=="main"}
    tools={}
    types=set(line.split())
    flying=bool(re.search(r"(?m)^(?:[a-z ]+, )*flying(?:, [a-z ,]+)?$",text))
    for k,m in top._setup(cards,rocks,price).items():
        if m.query:
            tools[k]=Tool(m.price,"search",m.query,1,m.other)
        elif m.outputs:
            tools[k]=Tool(m.price,"mana",m.outputs)
    for modes,k,_ in rocks:
        c=by_id[k]
        _,rule,code=mb._front(c)
        cost=mb.cost(code)
        if not cost or not modes or cost[0]>=price[0] or any(
                m.reserve or m.restrict or m.minimum or m.fee or m.activate or m.wait or m.aura
                or m.symbols_only or m.setup!=cost for m in modes):
            continue
        m=modes[0]
        if m.query and m.quantity==2 and "search your library" in rule:
            tools[k]=Tool(cost,"search",m.query,2)
        elif len(modes)>1 and all(len(v.outputs)==1 and "{t}: add " in rule for v in modes):
            tools[k]=Tool(cost,"mana",(ml._union(v.outputs[0] for v in modes),))
        elif re.search(r"(?m)^when this creature enters, create (?:a|two|three) treasure tokens?\.",rule):
            tools[k]=Tool(cost,"treasure",m.outputs)
    for k,c in by_id.items():
        kind,rule,code=mb._front(c)
        cost=mb.cost(code)
        if not cost or not mb.board_mana.simple(c):
            continue
        if (m:=_DISCOUNT.search(rule)) and m[1] in types and cost[0]<price[0]:
            tools[k]=Tool(cost,"reduce",(m[1],),number=int(m[2]))
        if ("creature" in types and {"enchantment","creature","artifact"}.intersection(kind.split())):
            if (mode:=_hasty(rule,types,flying)):
                tools[k]=Tool(cost,mode)
            if _VISIT in rule and "creature" in kind.split():
                tools[k]=Tool(cost,"visit")
    return {k:m._replace(line=mb._front(by_id[k])[0]) for k,m in tools.items()}


def _price(price,amount):
    return max(len(price[1]),price[0]-amount),price[1]


def _look(pile,values,limit,haste,urgency):
    """Consume the whole look. The unchosen cards go to the bottom."""
    upto=min(len(pile),limit)
    if not upto:
        return None
    seen=pile[-upto:]
    del pile[-upto:]
    # Only the visible cards enter the decision. A static haste grant
    # enabling an immediate attack can be worth a second look.
    chosen=max((k for k in seen if k in values),default=None,
               key=lambda k:(values[k]+(urgency if k in haste else 0),k in haste,k))
    if chosen is not None:
        seen.remove(chosen)
    # When two blocks could exhaust the deck the sequence is unsupported.
    # The order on the bottom cannot affect this bounded sample.
    pile[:0]=seen
    return chosen


def _payment(field,lands,rocks,treasures,price,line):
    """Number of one-use sources spent. Try a single paid filter."""
    ordinary=list(rocks)
    filters=[]
    for k in field:
        land=lands[k]
        output=land.mana | (land.extra if land.accepts(line) else 0)
        if land.fixed_choice:
            continue
        if land.minimum_lands:
            output=land.threshold_output if len(field)>=land.minimum_lands else 0
        if land.convert:
            filters.append((len(ordinary),land.convert))
        ordinary.extend([output]*land.amount)
    if len(ordinary)+len(treasures)<price[0]:
        return
    for spent in range(len(treasures)+1):
        pool=tuple(ordinary)+treasures[:spent]
        if _paid(tuple(m for m in pool if m),price):
            return spent
        for i,(cost,outputs) in filters:
            for j,m in enumerate(pool):
                if j!=i and m&cost and _paid(tuple(p for a,p in enumerate(pool) if p and a not in (i,j))+outputs,price):
                    return spent


class Table:
    def __init__(self,slots,lands,tools,queries,seed,*,held=None):
        self.turn=0
        self.rng=Random(seed)
        remaining=list(slots)
        if held is not None:
            remaining.remove(held)
        for attempt in range(2):
            self.pile=remaining.copy()
            self.rng.shuffle(self.pile)
            self.hand=[] if held is None else [held]
            self.hand.extend(self.pile.pop() for _ in range(7-len(self.hand)))
            if sum(k in lands for k in self.hand) in (2,3,4,5):
                break
        self.lands=lands
        self.queries=queries
        self.tools=tools
        self.field=[]
        self.ready=[]
        self.grave=[]
        self.prefer=frozenset()
        self.rocks=()
        self.treasure=()
        self.discount=0
        self.haste=False
        self.discounts=Counter()
        self.drops=0
        self.sacrifices=0
        self.short=()

    def cleanup(self):
        while len(self.hand)>7:
            k=min(self.hand,key=lambda key:(key in self.tools,key in self.lands))
            self.hand.remove(k)
            if k in self.lands:
                self.grave.append(k)

    def rank(self,k):
        l=self.lands[k]
        return (sum(bool(c&l.mana) for c in self.short),k in self.prefer,l.mana.bit_count(),l.entry=="open")

    def search(self,query):
        candidates=[k for k in self.queries[query] if k in self.pile]
        if candidates:
            k=max(candidates,key=self.rank)
            self.pile.remove(k)
            self.rng.shuffle(self.pile)
            return k

    def drop(self,cost,extra=False):
        if not extra and self.drops:
            return
        budget=len(self.field)+len(self.rocks)+len(self.treasure)+1
        use_now=budget>=cost or any(self.tools[k].price[0]==budget for k in self.hand if k in self.tools)
        def priority(k):
            l=self.lands[k]
            remaining=self.hand.copy()
            remaining.remove(k)
            ready=top._ready(l,field,remaining,self.lands,self.turn)
            search=bool(l.search and ready and any(t in self.pile for t in self.queries[l.search]))
            if search and l.fetched_tapped and not (l.passage and len(field)>=3):
                ready=False
            return (ready if use_now else not ready,search,self.rank(k))
        field=[self.lands[k] for k in self.field]
        k=max((k for k in self.hand if k in self.lands and self.lands[k].entry!="bounce"
               and (self.lands[k].mana or self.lands[k].convert or (self.lands[k].search and
                    any(t in self.pile for t in self.queries[self.lands[k].search])))),key=priority,default=None)
        if k is None:
            return
        self.hand.remove(k)
        l=self.lands[k]
        ready=top._ready(l,field,self.hand,self.lands,self.turn)
        if l.search and ready and (target:=self.search(l.search)):
            self.grave.append(k)
            self.sacrifices+=1
            k=target
            ready=((not l.fetched_tapped and top._ready(self.lands[k],field,self.hand,self.lands,self.turn))
                   or (l.passage and len(field)>=3))
        self.drops+=1
        self.field.append(k)
        if ready and not self.lands[k].creature:
            self.ready.append(k)
        return k

    def start(self,price):
        self.turn+=1
        self.hand.append(self.pile.pop())
        self.sacrifices=0
        self.ready=self.field.copy()
        for key in self.field.copy():
            l=self.lands[key]
            if not l.mana and l.search and (target:=self.search(l.search)):
                self.field.remove(key)
                self.ready.remove(key)
                self.grave.append(key)
                self.sacrifices+=1
                self.field.append(target)
                if not l.fetched_tapped and top._ready(self.lands[target],[self.lands[k] for k in self.field[:-1]],self.hand,self.lands,self.turn):
                    self.ready.append(target)
        self.drops=0
        self.short=tuple(c for c in set(price[1]) if sum(bool(c&self.lands[k].mana) for k in self.field)
                         +sum(bool(c&m) for m in self.rocks)<price[1].count(c))
        self.drop(price[0])

    def pay(self,price,line=""):
        return _payment(self.ready,self.lands,self.rocks,self.treasure,price,line)

    def spend(self,amount):
        self.treasure=self.treasure[amount:]

    def prepare(self,key,spent):
        self.hand.remove(key)
        self.spend(spent)
        m=self.tools[key]
        if m.kind=="search":
            for _ in range(m.number):
                if k:=self.search(m.output):
                    self.field.append(k)
            if m.land_to_hand and (k:=self.search(m.output)):
                self.hand.append(k)
        elif m.kind=="mana":
            self.rocks+=m.output
        elif m.kind=="treasure":
            self.treasure+=m.output
        elif m.kind=="reduce":
            self.discount+=m.number
            self.discounts[m.output[0]]+=m.number
        elif m.kind in ("entry","static"):
            self.haste=True

    def prepare_one(self):
        options=[]
        for k in self.hand:
            m=self.tools.get(k)
            if not m or m.kind=="visit" or self.haste and m.kind in ("static","entry"):
                continue
            spent=self.pay(m.price,m.line)
            if spent is not None:
                gain=m.number if m.kind in ("search","reduce") else len(m.output)
                options.append(((gain,bool(m.output),m.price[0]),k,spent))
        if options:
            _,k,spent=max(options)
            self.prepare(k,spent)
            return True
        return False


def _arrival(table,price,line):
    for turn in range(1,END+1):
        cost=_price(price,table.discount)
        table.start(cost)
        if (spent:=table.pay(cost,line)) is not None:
            table.spend(spent)
            return turn,False
        for k in table.hand:
            m=table.tools.get(k)
            if m and m.kind=="visit":
                reduction=sum(table.discounts[t] for t in m.line.split())
                if (spent:=table.pay(_price(m.price,reduction),m.line)) is not None:
                    table.spend(spent)
                    table.hand.remove(k)
                    return turn,True
        table.prepare_one()
        table.cleanup()
    return 0,False


def _mill(table,width,values):
    for _ in range(width):
        table.grave.append(table.pile.pop())
    for k in table.grave:
        if k not in values:
            continue
        land=table.lands[k]
        if land.entry=="bounce" or (not land.mana and land.search and
                not any(t in table.pile for t in table.queries[land.search])):
            continue
        table.grave.remove(k)
        table.field.append(k)
        return True
    return False


def _attack(table,price,line,kind,width,values,grants,natural,expected,bucket):
    turn,visit=_arrival(table,price,line)
    if not turn:
        return
    bucket["entered"]+=1
    bucket["visit"]+=visit
    bucket["early"]+=turn<END
    haste=natural or table.haste or visit
    if kind=="deploy":
        urgent=expected if turn==END and not haste else 0
        first=_look(table.pile,values,width,grants,urgent)
        haste=haste or first in grants
        bucket["entryHit"]+=first is not None
        if not haste:
            table.pile.pop()  # draw for the next turn before attacking
        second=_look(table.pile,values,width,(),0)
        timely=turn<END or haste
        bucket["attack"]+=timely
        bucket["attackHit"]+=timely and second is not None
        bucket["saved"]+=values.get(first,0)+(values.get(second,0) if timely else 0)
        bucket["laterCards"]+=not timely and second is not None
        bucket["productive"]+=first is not None or (timely and second is not None)
    else:
        # Attack-only triggers have no free entry. A temporary commander
        # leaves at end of turn and cannot make the following attack.
        for i,key in enumerate(("attack","secondAttack")):
            if i and visit:
                break
            if i or not haste:
                table.pile.pop()
            actual=turn+int(not haste)+i
            found=_mill(table,width,values)
            if actual<=END:
                bucket[key]+=1
                bucket[key+"Hit"]+=found
            elif actual<=LATER:
                bucket["laterCards"]+=found
    bucket["sameTurn"]+=haste


def _crew(cards,tools):
    # Keep a single use for each body. Do not assume a sacrifice, stun
    # removal, unknown power or a mana ability while also stationing.
    slots=[(c["oracleId"],c) for c in cards if c["role"]=="main" and c["oracleId"] not in tools
           and mb.board_mana.simple(c) and not re.search(
               r"sacrifice (?:a|another) (?:permanent|land)|stun counter",(c.get("text") or "").lower())]
    return {k:(power,price) for power,k,price in station_draw._bodies(slots)}


def _best_body(table,bodies,fee):
    choices=[]
    for k in table.hand:
        if k in bodies:
            power,(mv,pips)=bodies[k]
            spent=table.pay((mv+fee,pips),"creature")
            if spent is not None:
                choices.append((power,k,spent))
    return max(choices,default=None)


def _station(table,price,line,need,threshold,fee,bodies,bucket):
    aboard=power=charge=acts=losses=0
    for turn in range(1,END+1):
        previous=len(table.field)
        table.start(price)
        if charge>=threshold:
            losses+=table.sacrifices
        if not aboard and (spent:=table.pay(price,line)) is not None:
            aboard=turn
            table.spend(spent)
            charge+=power
            table.cleanup()
            continue
        if not aboard and table.prepare_one():
            table.cleanup()
            continue
        reserve=fee if aboard and table.field else 0
        body=_best_body(table,bodies,reserve)
        activate=bool(aboard and table.field and charge+power+(body[0] if body else 0)>=need
                      and (body or table.pay((fee,())) is not None))
        if not activate and reserve:
            body=_best_body(table,bodies,0)
        if body:
            amount,k,spent=body
            table.hand.remove(k)
            table.spend(spent)
            power+=amount
        elif activate:
            table.spend(table.pay((fee,())))
        if aboard:
            charge+=power
        if activate:
            acts+=1
            land=min(table.field,key=table.rank)
            table.field.remove(land)
            table.grave.append(land)
            table.hand.extend([table.pile.pop(),table.pile.pop()])
            before=table.sacrifices
            if not table.drops:
                table.drop(0)
            table.drop(0,extra=True)
            if acts<=2 and len(table.field)>=previous:
                bucket["paidDraws"]+=1
            # The sacrificed land pays the cost. The trigger must already
            # exist when that happens, including before any new fetches.
            if charge>=threshold:
                losses+=1+table.sacrifices-before
        table.cleanup()
    bucket["entered"]+=bool(aboard)
    bucket["charged"]+=charge>=threshold
    bucket["drain"]+=bool(losses)
    bucket["sacrificesOnline"]+=losses
    bucket["activated"]+=bool(acts)
    bucket["activations"]+=acts


@lru_cache(maxsize=64)
def _trials(slots,price,line,land_rows,tool_rows,kind,params,rows,seed=104729,trials=TRIALS):
    lands,tools,values=dict(land_rows),dict(tool_rows),dict(rows)
    queries={q:top._search(lands,q) for q in
             {l.search for l in lands.values() if l.search} | {m.output for m in tools.values() if m.kind=="search"}}
    grants={k for k,m in tools.items() if m.kind=="static"}
    keys=("entered","activated","charged","drain","sacrificesOnline","activations","paidDraws") if kind=="station" else (
        "entered","early","visit","sameTurn","attack","attackHit","laterCards",
        *(("entryHit","saved","productive") if kind=="deploy" else ("secondAttack","secondAttackHit")))
    bucket=Counter(dict.fromkeys(keys,0))
    for trial in range(trials):
        table=Table(slots,lands,tools,queries,seed+trial)
        if kind=="station":
            _station(table,price,line,*params,values,bucket)
        else:
            width,natural,expected=params
            _attack(table,price,line,kind,width,values,grants,natural,expected,bucket)
    result={k:v/trials for k,v in bucket.items()}
    if kind=="deploy":
        result.update(units=result["saved"]/2,cards=result["entryHit"]+result["attackHit"])
    elif kind=="recover":
        cards=result["attackHit"]+result["secondAttackHit"]
        result.update(units=cards,cards=cards)
    return tuple(result.items())


def measure(cards,leader,baseline,*,seed=104729,trials=TRIALS):
    if not baseline:
        return baseline
    line,text,code=mb._front(leader)
    price=mb.cost(code)
    kind=baseline["kind"]
    if not price or not 1<=price[0]<=END or baseline.get("sample",0)>12:
        return baseline
    lands={}
    _,rocks,_,_=mb._inputs(cards,land_index=lands)
    slots=tuple(sorted(c["oracleId"] for c in cards if c["role"]=="main" for _ in range(c["quantity"])))
    if len(slots) not in (98,99):
        return baseline
    tools=_tools(cards,rocks,price,line,text)
    if kind=="station":
        threshold=baseline["threshold"]
        if not re.search(rf"^{threshold}\+ \| [a-z, ]+\nwhenever you sacrifice a land, each opponent loses 2 life\.",text,re.M):
            return baseline
        params=(baseline["need"],threshold,baseline["fee"])
        rows=_crew(cards,tools)
    else:
        params=(baseline["sample"],bool(_KEYWORD.search(text)),baseline.get("expected",0))
        if kind=="deploy":
            targets=set(baseline["targets"])
            rows={c["oracleId"]:min(leader["mana_value"],(c.get("faces_json") or [c])[0]["mana_value"])
                  for c in cards if c["role"]=="main" and c["oracleId"] in targets}
        else:
            rows={k:1 for k in baseline["targets"] if k in lands and not lands[k].back_face}
    timed=dict(_trials(slots,price,line,tuple(sorted(lands.items())),tuple(sorted(tools.items())),
                       kind,params,tuple(sorted(rows.items())),seed,trials))
    return {**baseline,**timed,"through":END,"trials":trials}
