"""Can a destroyed nontoken creature actually come back?

Stress a single destroy-all after turn five. Keep draws, land drops, lost
creatures and each payment in the same deal. A response in hand has to be
distinct from a lost target. Never assume opponents' graveyards are empty.
"""
from dataclasses import dataclass
from functools import lru_cache
import re

from . import board_mana, discount_lands, graveyard_routes as gy, mana_base as mb, mana_lands as ml
from .turn_finish import _combine


@dataclass(frozen=True)
class Action:
    mode: str
    price: tuple
    target: gy.Recovery | None = None
    kind: str = ""
    fragile: bool = False
    member: str = ""
    exclude: str = ""
    fee: tuple = (0,())


_LABEL = {
    "self": "Pay to return itself",
    "persist": "Return on death",
    "death": "Another creature returns on death",
    "hand": "Return to hand, then recast",
    "channel": "Discard to retrieve, then recast",
    "direct": "Return to the battlefield",
    "two": "Two targets and a new sacrifice",
    "shared": "Each player returns creatures",
    "delve": "Exile other losses to pay for delve",
    "aura": "Return with an attached enchantment",
    "ally": "Play the required type, then recast itself",
    "tribe": "Cast the enabler and replay a matching creature",
    "loyalty": "Pay starting loyalty to reanimate",
    "activate": "Pay for the enchantment, retrieval and recast",
    "mass": "Return your creatures together",
}
_COST = r"((?:\{(?:\d+|[wubrgc])\})+)"
_SELF = re.compile(r"^"+_COST+r": return this card from your graveyard to the battlefield(?: tapped)?\.$",re.M)
_CHANNEL = re.compile(r"^channel — "+_COST+r", discard this card: return target (?:creature )?card from your graveyard to your hand\.$",re.M)
_HAND = re.compile(r"(?:you may )?return (?:a |target )?(?:creature or land |creature |permanent |nonland permanent )?"
                   r"card from your graveyard to your hand\.")
_DEATH = re.compile(r"put target non-([a-z]+) creature card from a graveyard onto the battlefield under your control\.")
_SAC = ("choose two target creature cards in your graveyard. sacrifice a creature. "
        "if you do, return the chosen cards to the battlefield tapped.")
_EXCLUDE = re.compile(r"as an additional cost|cast this spell only|choose one or more|"
                      r"exile (?:it|that creature|them) at|sacrifice (?:it|that creature|them) at|"
                      r"at the beginning of the next end step|activate only|\bspree\b")


def _own(card,subject):
    name=(card.get("card_name") or "").lower()
    return subject in ("this creature","this permanent",name,name.split(",")[0])


def _upfront(card,line,prefix):
    if {"instant","sorcery"}.intersection(line.split()):
        return prefix in ("","mill three cards, then ","choose one —\n• ") or bool(re.fullmatch(
            r"surveil \d+, then ",prefix)) or bool(re.fullmatch(
            r"choose one\. if you control a commander as you cast this spell, you may choose both instead\.\n"
            r"(?:• [^\n]+\n)?• ",prefix))
    match=re.fullmatch(r"when(?:ever)? ([^,\n]+) enters(?: or attacks)?, (?:you may )?",prefix.split("\n")[-1])
    return bool(match and _own(card,match[1]))


def _action(card):
    line,raw,code=mb._front(card)
    if ("land" in line.split() or mb._land_back(card) or card.get("layout") in ("split","adventure")
            or _EXCLUDE.search(raw)):
        return
    text=re.sub(r"\s*\([^()]*\)","",raw)
    if m:=_CHANNEL.search(text):
        if fee:=mb.cost(m[1].upper()):
            return Action("channel",fee)
    if "creature" in line.split():
        if m:=_SELF.search(text):
            if fee:=mb.cost(m[1].upper()):
                return Action("self",fee)
        if re.search(r"(?m)^(?:undying|persist)$",text) and "enters with" not in text:
            if "persist" not in text or (str(card.get("toughness")).isdecimal() and int(card["toughness"])>1):
                return Action("persist",(0,()))
        m=re.search(r"(?m)^when ([^,\n]+) dies, choose one —\n((?:• [^\n]+(?:\n|$))+)",text)
        if m and _own(card,m[1]) and (target:=_DEATH.search(m[2])):
            return Action("death",(0,()),kind=target[1])
    price=mb.cost(code)
    if not price:
        return
    if (m:=_HAND.search(text)) and _upfront(card,line,text[:m.start()]):
        return Action("hand",price)
    if "creature" in line.split():
        if m:=re.search(r"(?m)^you may cast this card from your graveyard as long as you control an? ([a-z]+)\.$",text):
            return Action("ally",price,member=m[1])
        if m:=re.search(r"(?m)^once during each of your turns, you may cast an? ([a-z]+) creature spell from your graveyard\.$",text):
            return Action("tribe",price,member=m[1])
    if "planeswalker" in line.split() and str(card.get("loyalty")).isdecimal():
        for m in re.finditer(r"(?m)^[−-](\d+): (?:mill \w+ cards, then )?(?:you may )?return target creature card "
                             r"from your graveyard to the battlefield\.",text):
            if int(m[1])<=int(card["loyalty"]):
                return Action("loyalty",price)
    if "enchantment" in line.split():
        if m:=re.fullmatch(_COST+r"(?:, pay \d+ life)?: return target creature card from your graveyard to your hand\.",text):
            if fee:=mb.cost(m[1].upper()):
                return Action("activate",price,fee=fee)
        if ("when this enchantment enters, if it's on the battlefield, it becomes an aura" in text and
                "put target creature card from a graveyard onto the battlefield under your control and attach this enchantment to it." in text):
            return Action("aura",price)
    if ("aura" in line.split() and text.startswith("enchant creature card in a graveyard\nwhen this aura enters,")
            and "return enchanted creature card to the battlefield under your control" in text):
        return Action("aura",price,fragile="gets -1/-1" in text)
    if ("sorcery" in line and text.startswith("delve\nfor each player, choose up to one target creature card in that player's graveyard. "
                                                "put those cards onto the battlefield under your control.")):
        return Action("delve",price)
    if "sorcery" in line and (m:=re.match(
            r"return any number of target creature cards with total power (\d+) or less from your graveyard to the battlefield\.",text)):
        # Need only one legal target for the binary recovery test.
        return Action("mass",price,gy.Recovery(("creature",),None,"your",True,0,"On resolution",None,int(m[1])))
    if "sorcery" in line:
        if m:=re.fullmatch(r"return all ([a-z]+) creature cards from your graveyard to the battlefield"
                           r"(?: tapped)?(?:, then destroy all ([a-z]+)s)?\.",text):
            return Action("mass",price,member=m[1],exclude=m[2] or "")
        if text.startswith("for each player, choose a creature card in that player's graveyard. "
                           "put those cards onto the battlefield under your control."):
            return Action("direct",price)
    if text==_SAC and "sorcery" in line:
        return Action("two",price)
    if gy.MASS.fullmatch(text.rstrip(".")) and "all creature cards" in text and "sorcery" in line:
        return Action("shared",price)
    m=gy.CLAUSE.search(text)
    if not m or not _upfront(card,line,text[:m.start()]) or m["where"]=="their":
        return
    if re.search(r"under (?:its|their) owners?.? control",text[m.end():]) and m["where"]=="all":
        return
    tags=frozenset((card.get("roleTags") or {}).get("Recursion",()))
    # A separately chosen mode need not pay the costs of its neighbors.
    clause=text[m.start():].split("\n")[0] if "• " in text[:m.start()] else text
    candidate=gy.detect(clause,tags,require_tag=False)
    if not candidate or candidate.delay!=0 or not set(candidate.kinds)&{"permanent","artifact","creature"}:
        return
    if "two target" in m[0] or "up to two" in m[0]:
        return
    return Action("mass" if candidate.multi else "direct",price,candidate,fragile="with a -1/-1 counter on it" in text)


def paid_self_only(card):
    text=mb._front(card)[1]
    return bool(_SELF.search(text) and not re.search(
        r"(?m)^(?:flashback|retrace|jump-start|escape|aftermath|unearth|encore|disturb|dredge|harmonize|eternalize|embalm)\b",text))


def _body(card):
    line,text,code=mb._front(card)
    if ("creature" not in line.split() or not board_mana.simple(card)
            or "indestructible" in text or "as long as" in text and "isn't a creature" in text
            or re.search(r"exile (?:this creature|it) at the beginning|evoke only|\bvanishing\b",text)):
        return
    return mb.cost(code)


def _deaths(hands,pay,bodies):
    """One ordinary creature per turn, favoring the largest paid investment."""
    lost={i:0 for i,_,_ in bodies}
    ordered=sorted(bodies,key=lambda row:(-row[2][0],row[0]))
    for t in range(1,6):
        free=ml.FULL
        for i,_,price in ordered:
            play=free & hands[t][i] & ~lost[i] & pay(t,price)
            lost[i]|=play
            free&=~play
    return lost


def _member(card,kind):
    line,text,_=mb._front(card)
    return kind in line.partition("—")[2].split() or "changeling" in text.splitlines()


def _by_turn(action,source,source_mask,valid,bodies,lost,hands,pay,turn):
    mode=action.mode
    due=action.price
    if mode=="ally":
        hit=0
        for i,c,price in bodies:
            if i!=source and _member(c,action.member):
                cost=hands[turn][i] & pay(turn,_combine(due,price))
                if turn==7:
                    cost |= hands[6][i] & pay(6,price) & pay(7,due)
                hit |= cost & ~lost[i]
        return source_mask & hit
    if mode in ("persist","self"):
        return source_mask & pay(turn,due)
    one,two=ml.counts((lost[i] for i,_,_ in valid),2)[1:]
    if mode=="death":
        return source_mask & one
    held=hands[turn][source] & ~source_mask
    if not (one & held):
        return 0
    if mode=="delve":
        # Reserve one legal target. Only other lost bodies are available
        # for delve and none can replace a colored mana symbol.
        generic=due[0]-len(due[1])
        dead=ml.counts((lost[i] for i,_,_ in valid),generic+1)
        hit=0
        for n in range(generic+1):
            hit |= dead[n+1] & pay(turn,(due[0]-n,due[1]))
        return held & hit
    if mode in ("hand","channel","tribe","activate"):
        # A card returned on turn six can be cast on seven. A card
        # retrieved this turn still needs the combined colored cost.
        deployed=(hands[6][source] & pay(6,due)) if turn==7 else 0
        full=_combine(due,action.fee)
        earlier=(hands[6][source] & pay(6,full)) if turn==7 else 0
        hit=0
        for i,_,price in valid:
            now=pay(turn,_combine(full,price))
            if action.fee[0]:
                now |= deployed & pay(turn,_combine(action.fee,price))
            hit |= lost[i] & held & (now | (earlier & pay(turn,price)))
        return hit
    if mode=="two":
        # Targets are chosen before the sacrifice. Require another
        # body in hand or paid for after the sweep on the preceding turn.
        hit=0
        for i,_,price in bodies:
            if i==source:
                continue
            cost=hands[turn][i] & pay(turn,_combine(due,price))
            if turn==7:
                cost|=hands[6][i] & pay(6,price) & pay(7,due)
            hit|=cost & ~lost[i]
        return held & two & hit
    return held & one & pay(turn,due)


def measure(cards,leaders,covered):
    size=sum(c["quantity"] for c in cards if c["role"]=="main")
    if size not in (98,99):
        return
    actions={c["oracleId"]:a for c in cards if c["role"]=="main" and
             re.search(r"graveyard|persist|undying",c.get("text") or "",re.I) and (a:=_action(c))}
    if not actions:
        return
    lands,rocks,_,_=mb._inputs(cards)
    slots=mb._nonland_slots(cards,lands,rocks)
    if len(lands)+len(slots)!=size:
        return
    bodies=[(i,c,price) for i,c in slots if (price:=_body(c)) and price[0]<=5]
    if not bodies:
        return
    hands=mb._hands(size,len(lands))
    # Preserve slot numbers but avoid depending on a land creature that
    # the same sweep would destroy. No commander or rock is assumed.
    safe=tuple(l._replace(mana=0,extra=0) if l.creature else l for l in lands)
    pips=tuple(sorted({p for c in leaders if (cost:=mb.cost(mb._front(c)[2])) for p in cost[1]}))
    history=[]
    discount_lands.sequence(safe,hands,(6,pips[:6]),"",history=history,through_last=True)

    @lru_cache(None)
    def pay(t,price):
        return history[t-1][0](price)

    lost=_deaths(hands,pay,bodies)
    had=ml.counts(lost.values(),1)[1]
    survivors={i for i,c,_ in bodies if (a:=actions.get(c["oracleId"])) and a.mode=="persist"}
    by_card={}
    for i,c in slots:
        key=c["oracleId"]
        action=actions.get(key)
        if not action:
            continue
        targets=[row for row in bodies if row[0]!=i and row[0] not in survivors and
                 (not action.target or action.target.matches(row[1])) and
                 (not action.fragile or (str(row[1].get("toughness")).isdecimal() and int(row[1]["toughness"])>1)) and
                 (not action.member or _member(row[1],action.member)) and
                 (not action.exclude or not _member(row[1],action.exclude)) and
                 (not action.kind or not _member(row[1],action.kind))]
        results=by_card.setdefault(key,[0,0])
        for n,t in enumerate((6,7)):
            results[n]|=_by_turn(action,i,lost.get(i,0),targets,bodies,lost,hands,pay,t)
        results[1]|=results[0]
    return _report(actions,by_card,had,covered,size)


def _report(actions,by_card,had,covered,size):
    summary={}
    counts=[]
    for n in (0,1):
        all_hits=shared=overlap=0
        for key,mask in by_card.items():
            if actions[key].mode=="shared":
                shared |= mask[n]
            else:
                all_hits |= mask[n]
                if key in covered:
                    overlap |= mask[n]
        counts.append((all_hits.bit_count(),shared.bit_count(),(all_hits & ~overlap).bit_count()))
    units=sum(c[2]*size/(13+n) for n,c in enumerate(counts))/(2*ml.TRIALS)
    for k,(t6,t7) in sorted(by_card.items()):
        mode=actions[k].mode
        summary[k]=dict(method=_LABEL[mode],shared=mode=="shared",credited=k in covered,
                        selfOnly=mode=="self",
                        six=t6.bit_count()/ml.TRIALS,seven=t7.bit_count()/ml.TRIALS)
    return dict(trials=ml.TRIALS,lost=had.bit_count()/ml.TRIALS,
                six=counts[0][0]/ml.TRIALS,seven=counts[1][0]/ml.TRIALS,
                shared=counts[1][1]/ml.TRIALS,new=counts[1][2]/ml.TRIALS,
                units=round(units,6),cards=summary)
