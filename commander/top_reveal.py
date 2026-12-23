"""Paid entry and the first attack for free spells limited by distinct land names."""
from collections import Counter
from functools import lru_cache
from random import Random
import re
from typing import NamedTuple

from . import mana_base as mana, mana_lands as ml
from .turn_finish import _open, _paid

TRIALS = 2048
DEADLINE = 7
RULE = re.compile(
    r"whenever ([^.\n]+?) enters or attacks, reveal the top card of your library\. "
    r"you may cast that card without paying its mana cost if that spell['’]s mana value is "
    r"equal to or less than the number of differently named lands you control\. "
    r"if it['’]s a land card, you may put it onto the battlefield tapped\. "
    r"if that card is still on top of your library, draw a card\.")
_UNSUPPORTED = re.compile(
    r"as an additional cost|cast this spell only|you can['’]t cast|this spell can['’]t be cast|"
    r"\bspree\b|choose one or more|target (?:\w+ )?(?:spell|ability)\b|"
    r"target .+? card (?:in|from) (?:a|your) graveyard|(?:destroy|exile) all creatures")


def _free(card):
    """Mana saved by an ordinary front-face cast. No assumed spell on the stack."""
    line,text,code = mana._front(card)
    if "land" in line.split() or card.get("layout") in ("split","adventure","prototype"):
        return
    price = mana.cost(code)
    if not price or _UNSUPPORTED.search(text):
        return
    return price[0]


class Setup(NamedTuple):
    price: tuple
    query: tuple = ()
    outputs: tuple = ()
    other: bool = False
    effect: str = ""


def _setup(cards, rocks, price):
    # Only one setup spell before a new turn. Leave out one-use mana,
    # activated searches, reserved items and conditional or restricted mana.
    options = {}
    by_id = {c["oracleId"]: c for c in cards if c["role"]=="main"}
    for k,c in by_id.items():
        line,text,code = mana._front(c)
        cost = mana.cost(code)
        if not cost or cost[0]>=price[0]:
            continue
        if ("enchantment" in line or "creature" in line) and text=="you may play an additional land on each of your turns.":
            options[k]=Setup(cost,effect="extra")
        elif ("enchantment" in line or "creature" in line) and re.fullmatch(
                r"(?:landfall — )?whenever a land you control enters, add one mana of any color\.",text):
            options[k]=Setup(cost,effect="landfall")
        elif text=="draw a card. you may put a land card from your hand onto the battlefield.":
            options[k]=Setup(cost,effect="spiral")
    for modes,k,_ in rocks:
        if len(modes)!=1:
            continue
        m = modes[0]
        if (m.setup[0]>=price[0] or m.reserve or m.aura or m.fee or m.minimum or m.activate
                or m.restrict or m.symbols_only or m.wait or m.quantity!=1 or
                m.setup!=mana.cost(mana._front(by_id[k])[2])):
            continue
        text = mana._front(by_id[k])[1]
        if m.query and "search your library" in text:
            other = "the other into your hand" in text
            options[k]=Setup(m.setup,m.query,other=other)
        elif m.outputs and "{t}: add " in text and not _UNSUPPORTED.search(text):
            options[k]=Setup(m.setup,outputs=m.outputs)
    return options


def measure(cards, leader, threats):
    price = mana.cost(leader.get("mana_cost") or "")
    if not price or not 1<=price[0]<=DEADLINE:
        return
    lands = {}
    _,rocks,_,_ = mana._inputs(cards,land_index=lands)
    if any(l.back_face for l in lands.values()):
        return  # The front and the possible land drop must share one slot.
    slots = tuple(sorted(c["oracleId"] for c in cards if c["role"]=="main" for _ in range(c["quantity"])))
    if len(slots) not in (98,99):
        return
    spells = {c["oracleId"]:mv for c in cards if c["role"]=="main" and (mv:=_free(c)) is not None}
    setup = _setup(cards,rocks,price)
    pressure = tuple(sorted(cards[i]["oracleId"] for i in threats if cards[i]["role"]=="main"))
    record = dict(_trials(slots,price,tuple(sorted(lands.items())),tuple(sorted(setup.items())),
                          tuple(sorted(spells.items())),pressure))
    # Access to a threshold conditional on reaching that trigger, before
    # observing its top card. This is not a chance to find a particular card.
    for prefix in ("entry","attack"):
        counts = record.pop(prefix+"Counts")
        total = sum(counts)
        record[prefix+"Limit"] = [sum(counts[k:])/total if total else 0. for k in range(len(counts))]
    record.update(kind="reveal",trials=TRIALS,turn=DEADLINE,targets=sorted(spells))
    return record


def _search(lands, query):
    keys = tuple(sorted(lands))
    return tuple(keys[i] for i in ml.targets(tuple(lands[k] for k in keys),query))


def _tap(l, count):
    if l.fixed_choice or l.restrict:
        return ()
    if l.minimum_lands:
        return (l.threshold_output,)*l.amount if count>=l.minimum_lands else ()
    return (l.mana,)*l.amount if l.mana else ()


def _ready(land,field,remaining,lands,turn):
    if land.entry=="reveal":
        return any(k in lands and set(land.check).intersection(lands[k].types) for k in remaining)
    return _open(land,field,turn)


def _resolve(k,names,lands,spells,threats):
    if k in lands:
        return "land",0,False
    mv = spells.get(k)
    if mv is not None and mv<=names:
        return "spell",mv,k in threats
    return "draw",0,False


@lru_cache(maxsize=64)
def _trials(slots,price,land_rows,setup_rows,spell_rows,threats):
    lands,setup,spells = dict(land_rows),dict(setup_rows),dict(spell_rows)
    search = {q:_search(lands,q) for q in
              {l.search for l in lands.values() if l.search} | {m.query for m in setup.values() if m.query}}
    totals = Counter()
    limits = [[0]*(2*DEADLINE+3) for _ in range(2)]
    rainbow = ml.mask('WUBRG')
    needs = tuple((mask,n) for mask,n in mana.requirements(price) if mask!=ml.ANY)
    sources = {k for k,l in land_rows if l.entry!="bounce" and
               (l.mana or l.search or l.minimum_lands) and not (l.restrict or l.fixed_choice)}
    for trial in range(TRIALS):
        rng = Random(801025+trial)
        library = list(slots)
        rng.shuffle(library)
        hand = [library.pop() for _ in range(7)]
        names = set()
        field = []
        rocks = ()
        extra_drops = landfall = 0
        entered = False
        pressured = False

        def choose(query):
            # Use only the set of searchable cards, never their order.
            # Remove a physical target, then randomize the remaining pile.
            live = [k for k in search[query] if k in library and k in sources]
            if not live:
                return
            k = max(live,key=lambda k:rank(k))
            library.remove(k)
            rng.shuffle(library)
            return k

        def resolve_setup(k):
            nonlocal rocks,extra_drops,landfall
            _,query,outputs,other,effect = setup[k]
            if effect=="landfall":
                landfall+=1
            elif effect in ("extra","spiral"):
                if effect=="spiral":
                    hand.append(library.pop())
                else:
                    extra_drops+=1
                # Already spent mana on this spell. This land matters on
                # the next turn, never retroactively for the earlier cast.
                drop=max((v for v in hand if v in sources),key=rank,default=None)
                if drop:
                    hand.remove(drop)
                    names.add(drop)
                    field.append(lands[drop])
            elif query:
                found = choose(query)
                if found:
                    names.add(found)
                    field.append(lands[found])
                    if other and (extra:=choose(query)):
                        hand.append(extra)
            else:
                rocks += outputs

        for turn in range(1,DEADLINE+1):
            hand.append(library.pop())
            ready_lands = field.copy()
            temporary = ()
            pool = rocks + tuple(m for l in field for m in _tap(l,len(field)))
            short = [mask for mask,n in needs if sum(bool(m&mask) for m in pool)<n]
            pending = [setup[k].price for k in hand if k in setup] if not entered else []

            def rank(k):
                land = lands[k]
                return (sum(bool(mask&land.mana) for mask in short), k not in names,
                        land.mana.bit_count(), land.entry=="open")

            def priority(k):
                l = lands[k]
                ready = _ready(l,field,(x for x in hand if x!=k),lands,turn)
                extra = _tap(l,len(field)+1) if ready else ()
                available = pool+extra+(rainbow,)*landfall
                colors,novel,flex,_ = rank(k)
                return (not entered and _paid(available,price),
                        any(_paid(available,p) for p in pending),
                        bool(l.search and search[l.search]),colors,
                        novel, not ready, flex)

            for _ in range(1+extra_drops):
                choices = [k for k in hand if k in sources]
                if not choices:
                    break
                k = max(choices,key=priority)
                hand.remove(k)
                original = lands[k]
                ready = _ready(original,field,hand,lands,turn)
                temporary += (rainbow,)*landfall
                if original.search and ready and (found:=choose(original.search)):
                    temporary += (rainbow,)*landfall
                    k = found
                    ready = ((not original.fetched_tapped and _ready(lands[k],field,hand,lands,turn))
                             or (original.passage and len(field)>=3))
                names.add(k)
                field.append(lands[k])
                # A fifth land can switch on threshold sources even tapped.
                if ready:
                    ready_lands.append(lands[k])
                pool = rocks + temporary + tuple(m for l in ready_lands for m in _tap(l,len(field)))
                short = [mask for mask,n in needs if sum(bool(m&mask) for m in pool)<n]

            if not entered and not _paid(pool,price):
                usable = [k for k in hand if k in setup and _paid(pool,setup[k].price)]
                if usable:
                    tool = max(usable,key=lambda k:(len(setup[k].outputs)>1,bool(setup[k].query),setup[k].price[0]))
                    hand.remove(tool)
                    resolve_setup(tool)
                while len(hand)>7:
                    hand.remove(min(hand,key=lambda k:(k in sources,k in setup)))
                continue

            prefix = "attack" if entered else "entry"
            if not entered and turn<=price[0]:
                totals["curve"]+=1
            totals[prefix]+=1
            totals[prefix+"Names"]+=len(names)
            limits[int(entered)][min(len(names),len(limits[0])-1)]+=1
            card = library.pop()
            kind,saved,adds = _resolve(card,len(names),lands,spells,threats)
            totals[prefix+kind.title()]+=1
            totals["saved"]+=saved
            pressured |= adds
            if kind=="land":
                names.add(card)
                field.append(lands[card])
                # Keep a revealed fetch land in place while tapped. A search
                # on a later turn requires a target still in the library.
                land = lands[card]
                searchable = land.search and any(x in library for x in search[land.search])
                totals["manaLands"]+=bool(_tap(land,len(field)) or searchable)
            elif kind=="draw":
                hand.append(card)
            elif card in setup:
                resolve_setup(card)
            if entered:
                break
            while len(hand)>7:
                hand.remove(min(hand,key=lambda k:k in sources))
            entered=True
        totals["pressure"]+=pressured

    entry,attack = totals["entry"],totals["attack"]
    result = dict(curve=totals["curve"]/TRIALS,active=entry/TRIALS,repeat=attack/TRIALS,cards=(entry+attack)/TRIALS,
                  saved=totals["saved"]/TRIALS,lands=totals["manaLands"]/TRIALS,
                  pressure=totals["pressure"]/TRIALS)
    for idx,prefix in enumerate(("entry","attack")):
        result[prefix+"Counts"]=tuple(limits[idx])
        for event in ("Names","Land","Spell","Draw"):
            result[prefix+event]=totals[prefix+event]/max(1,totals[prefix])
    result["units"]=result["saved"]/2+result["lands"]
    return tuple(result.items())
