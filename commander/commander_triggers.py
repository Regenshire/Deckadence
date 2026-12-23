"""What the commander's own trigger can supply from this particular list.

Compare repeated free deployments, recovery of milled lands, and a paid
sequence of two spells. Only supported rule forms replace the generic
commander credit. The commander must be payable, and a separate attack
still requires it to survive. No deck identifiers are used.
"""
from collections import Counter
from math import comb
import re

from . import discount_lands, engine_clock, mana_base as mana, station_draw, top_reveal, trigger_clock, turn_finish

_WORDS = "zero one two three four five six seven eight nine ten eleven twelve".split()
_LOOK = re.compile(r"^whenever ([^.\n]+?) enters or attacks, look at the top (\w+) cards of your library\. "
                   r"you may put an? ([a-z]+) creature card from among them onto the battlefield\.", re.M)
_RETURN = re.compile(r"^whenever ([^.\n]+?) attacks, mill (\w+) cards\. "
                     r"then you may return a land card from your graveyard to the battlefield( tapped)?\.", re.M)
_COPY = re.compile(r"whenever you cast your second spell each turn, copy that spell if it targets a permanent or player, "
                   r"and you may choose new targets for the copy\.")
_PERMANENT = re.compile(r"\bany target\b|\btarget (?:non\w+ |attacking |other |tapped |untapped |token )*"
                        r"(?:land|artifact|enchantment|creature|permanent|planeswalker|battle|player|opponent)\b"
                        r"(?! (?:card|spell|ability))")
_AURA = re.compile(r"^enchant (?:non\w+ |tapped |untapped |legendary )*"
                   r"(?:land|artifact|enchantment|creature|permanent|planeswalker|player|opponent)\b"
                   r"(?! (?:card|spell|ability))")
_EXTRA = re.compile(r"\b(?:as an additional cost|cast this spell only|spree|choose one or more|unless you|"
                    r"you can't cast this spell|this spell can't be cast)\b")


def _number(s):
    return _WORDS.index(s) if s in _WORDS else int(s) if s.isdecimal() and len(s)<=2 else 0


def _self(card, subject):
    name = card["card_name"].lower()
    return subject in (name,name.split(",")[0],name.split(" of ")[0],"this creature","this permanent")


def _hit(size, slots, width):
    return 1 - comb(size-slots,width)/comb(size,width)


def _deploy(cards, leader, kind, width, size, active):
    values = Counter()
    targets = []
    for card in cards:
        if card["role"] != "main":
            continue
        types = card["type_line"].lower().split(" // ")[0]
        if "creature" not in types.split() or not (
                kind in types.partition("—")[2].split() or "Changeling" in (card.get("keywords") or ())):
            continue
        # The permanent goes onto the battlefield. No cast triggers, back
        # faces, kicked prices, X payments or adventure spell are included.
        mv = (card.get("faces_json") or [card])[0].get("mana_value")
        if not isinstance(mv,(int,float)) or mv<0:
            continue
        values[min(mv,leader["mana_value"])] += card["quantity"]
        targets.append(card["oracleId"])
    # E[max] as a sum of tail probabilities, including the misses. A hit
    # replaces at most one card per look even when several qualify.
    count = sum(values.values())
    hit = _hit(size,count,width)
    previous = expected = 0.
    remaining = count
    for price,n in sorted(values.items()):
        expected += (price-previous)*_hit(size,remaining,width)
        remaining -= n
        previous = price
    # Entry, then the next attack. Each random block has the same marginal
    # distribution without assuming the two looks are independent.
    # The two looks divide by two mana per ordinary unit (slot_weight).
    return dict(kind="deploy", subtype=kind.title(), slots=count, sample=width, hit=hit,
                expected=expected, active=active, targets=sorted(targets),
                units=active*expected, cards=active*2*hit)


def _recover(cards, width, size, active, notes):
    # Only use library lands with a recognized source, including an eligible
    # fetch. An MDFC with a land back is a spell in the graveyard.
    sources = [c for c in cards if c["role"]=="main" and
               "land" in c["type_line"].lower().split(" // ")[0].split() and
               any(notes.get(c["oracleId"],{}).get(key) for key in ("colors","alternate"))]
    slots = sum(c["quantity"] for c in sources)
    first = _hit(size,slots,width)
    # A land left over from the first batch can cover a blank second batch.
    # With no land in the second batch, the first must contain at least two.
    other = size-width
    second = first
    if slots<=other:
        blank = 1-first
        one = slots*comb(other-slots,width-1)/comb(other,width)
        second += blank*max(0.,_hit(other,slots,width)-one)
    units = active*(first+second)
    return dict(kind="recover", slots=slots, sample=width, hit=first, repeat=second,
                active=active, targets=sorted({c["oracleId"] for c in sources}),
                units=units, cards=units)


def _cast(card):
    """Ordinary casts from hand. An ability's target is not a spell target."""
    line, text, code = mana._front(card)
    if ("land" in line.split() or _EXTRA.search(text) or
            card.get("layout") in ("split","adventure","modal_dfc","prototype")):
        return
    price = mana.cost(code)
    if not price:
        return
    targeted = False
    if "aura" in line.split():
        targeted = bool(_AURA.match(text))
        if not targeted:
            return
    elif "instant" in line or "sorcery" in line:
        # Ignore reminder text and activated abilities such as cycling.
        spell = "\n".join(s for s in re.sub(r"\([^)]*\)", "",text).splitlines() if ":" not in s)
        targeted = bool(_PERMANENT.search(spell))
        if not targeted and re.search(r"\btarget\b",spell):
            return
    return price,targeted


def _second_spell(cards, leader, size):
    price = mana.cost(leader.get("mana_cost") or "")
    if not price or not 1 <= price[0] <= 6:
        return
    lands,rocks,_,_ = mana._inputs(cards)
    slots = mana._nonland_slots(cards,lands,rocks)
    if len(slots)+len(lands)!=size:
        return
    turn = price[0]+1
    hands = mana._hands(size,len(lands))
    active,pay = discount_lands.sequence(lands,hands,price,leader["type_line"].lower())
    candidates = []
    for i,c in slots:
        candidate = _cast(c)
        if candidate and candidate[0][0]<=turn:
            candidates.append((i,hands[turn][i]&active,*candidate,c["oracleId"]))
    # Reserve both physical cards and pay the entire pair with one pool of
    # untapped lands. Choose the largest copy when several orders are legal.
    pair = copied = saved = 0
    targets = set()
    for i,seen,cost,eligible,key in sorted(candidates,key=lambda x:x[2][0],reverse=True):
        for j,other,start,_,_ in candidates:
            possible = seen & other & ~(copied if eligible else pair)
            if i==j or not possible or cost[0]+start[0]>turn:
                continue
            possible &= pay((cost[0]+start[0],tuple(sorted(cost[1]+start[1]))))
            pair |= possible
            if eligible:
                if possible:
                    targets.add(key)
                copied |= possible
                saved += cost[0]*possible.bit_count()
    return dict(kind="second", active=active.bit_count()/mana.TRIALS, turn=turn,
                pair=pair.bit_count()/mana.TRIALS, hit=copied.bit_count()/mana.TRIALS,
                expected=saved/mana.TRIALS, units=saved/(2*mana.TRIALS),
                targets=sorted(targets))


def estimate(cards, leaders, size, base, threats=()):
    """Use a single identifiable commander. Keep ordinary paired credit otherwise."""
    if not base or len(leaders)!=1 or size not in (98,99):
        return
    leader = leaders[0]
    text = (leader.get("text") or "").lower()
    if " // " in leader["type_line"]:
        return
    if (m:=top_reveal.RULE.search(text)) and _self(leader,m[1]):
        return top_reveal.measure(cards, leader, threats)
    if "creature you control explores" in text:
        return turn_finish.explore(cards,leader)
    if "station" in text and "sacrifice a land" in text:
        return trigger_clock.measure(cards,leader,station_draw.estimate(cards,leader,size,text))
    if _COPY.search(text):
        return _second_spell(cards,leader,size)
    if measured:=engine_clock.measure(cards,leader):
        return measured
    test = base["tests"].get(leader["oracleId"])
    if not test:
        return
    if (m:=_LOOK.search(text)) and _self(leader,m[1]) and 0<(width:=_number(m[2]))<=size//2:
        return trigger_clock.measure(cards,leader,_deploy(cards,leader,m[3],width,size,test["paid"]))
    if (m:=_RETURN.search(text)) and _self(leader,m[1]) and 0<(width:=_number(m[2]))<=size//2:
        return trigger_clock.measure(cards,leader,_recover(cards,width,size,test["paid"],base["landModes"]))
