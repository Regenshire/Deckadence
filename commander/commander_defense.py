"""Measure affordable commander saves using the same deals as the mana test.

Each challenge is a rules example, not an estimated metagame frequency.
Average across cast turns and leaders. Union successful deals within a test
so several redundant spells or two commanders cannot multiply one response.
"""
from collections import defaultdict
from functools import lru_cache
import re

from . import mana_base as mana, protection
from .graveyard_routes import castable_faces


# One black targeted destroy, one white targeted exile, one destroy-all.
DESTROY, EXILE, SWEEP = 1, 2, 4
CHALLENGES = ((DESTROY, "targeted destruction (black)"),
              (EXILE, "targeted exile (white)"), (SWEEP, "destroy all creatures"))
_INTEREST = re.compile(r"hexproof|shroud|indestructible|protection from|phases? out|"
                       r"dies[^\n]*return|gains? persist", re.I)
_RETURN = re.compile(r'\btarget creature(?: you control)? [^.\n]*\bgains? [“"]when this creature dies, '
                     r"return it to the battlefield(?: tapped)? under (?:its owner.s|your) control")
_PERSIST = re.compile(r"\b(?:another )?target creature(?: you control)? gains persist until end of turn")
_SYMBOLS = re.compile(r"\{(?:[0-9]+|[wubrgc](?:/[pwubrg])?)\}")


def _coverage(effect):
    result = 0
    if re.search(r"\bphases? out\b",effect):
        return DESTROY | EXILE | SWEEP
    if (("indestructible" in effect and "if the gift was promised" not in effect)
            or _RETURN.search(effect) or _PERSIST.search(effect)):
        result |= DESTROY | SWEEP
    if re.search(r"\bshroud\b|\bhexproof\b(?! from)",effect):
        result |= DESTROY | EXILE
    for choice in re.finditer(r"\b(?:protection|hexproof) from ([^.\n]+)",effect):
        colors = choice[1].split(" until ")[0]
        if "of your choice" in colors or "chosen color" in colors or "everything" in colors or "each color" in colors:
            result |= DESTROY | EXILE
        if "black" in colors:
            result |= DESTROY
        if "white" in colors:
            result |= EXILE
    return result


def _method(card,leader):
    method = protection.route(card,leader,include_effect=True)
    if not method:
        return None
    face = castable_faces(card)[method["face"]]
    line = (face.get("type_line") or "").lower()
    raw = (face.get("oracle_text") or face.get("text") or "").lower()
    text = re.sub(r"\([^()]*\)","",raw)
    setup = mana.cost((face.get("mana_cost") or "").replace("{X}","") or "{0}")
    if not setup or "as an additional cost to cast" in text or "spree" in text:
        return None
    mode = method["mode"]
    if mode == "hand":
        fee = setup if method["fee"] else (0,())
    elif mode in ("activate","equip"):
        if "aura" in line:  # Cannot already be attached to the incoming commander.
            return None
        symbols = "".join(_SYMBOLS.findall(method.get("symbols",method["note"]).lower())).upper()
        # Use mana instead of assuming a life payment is available.
        fee = mana.cost(symbols.replace("/P}","}") or "{0}")
    else:
        return None
    if not fee or fee[0] != method["fee"]:
        return None
    effect = method["effect"]
    if "phases out until" in effect or "if you control another" in effect:
        return None
    covers = _coverage(effect)
    # A normal death-return trigger requires leaving the commander in the
    # graveyard. It cannot recover an exiled creature or preserve counters.
    if not covers:
        return None
    return mode,line,setup,fee,covers,method["benefit"]


def _windows(cards,leaders,answers):
    candidates = [c for i,c in enumerate(cards) if i not in answers and c["role"]=="main"
                  and not mana._land_back(c) and _INTEREST.search(c.get("text") or "")]
    if not candidates:
        return
    for leader in leaders:
        line,text,code = mana._front(leader)
        price = mana.cost(code)
        if "creature" not in line.split() or not price or price[0]>7:
            continue
        innate = 0
        for key in re.split(r", |\n",text):
            if re.fullmatch(r"(?:hexproof|shroud|indestructible|protection from (?:white|black|everything))",key.strip()):
                innate |= _coverage(key)
        methods = {}
        for card in candidates:
            m = _method(card,leader)
            if m and m[4] & ~innate:
                methods[card["oracleId"]] = m
        yield leader,line,price,innate,methods


def measure(cards, leaders, answers):
    windows = list(_windows(cards,leaders,set(answers)))
    if not any(w[-1] for w in windows):
        return None
    size = sum(c["quantity"] for c in cards if c["role"]=="main")
    if size not in (98,99):
        return None
    lands,rocks,_,_ = mana._inputs(cards)
    positions = defaultdict(list)
    for i,c in mana._nonland_slots(cards,lands,rocks):
        positions[c["oracleId"]].append(i)
    if any(i>=size for slots in positions.values() for i in slots):
        return None
    hands = mana._hands(size,len(lands))
    # No speculative board, commander mana, or imprint of either reserved
    # card. Preserve accelerator positions even for ineligible modes.
    solve,permits = mana._solver(size,lands,rocks)
    @lru_cache(None)
    def payment(t,price,line,other,prepared,skip=None):
        permitted = permits(line)
        if other is not None:
            permitted &= permits(other)
        # A restricted source must be legal for both spells. After paying
        # for a permanent on a prior turn, don't also assume a rock was set up.
        allowed = () if prepared else tuple(
            (j,tuple(m for m in modes if not m.reserve and not m.restrict and not m.minimum))
            for j,(modes,_,_) in enumerate(rocks))
        return solve(price,skip,allowed,False,permitted,t)[2]

    makers = {oid for _,oid,_ in rocks}
    records = []
    results = {}
    units = quick = 0.
    for leader,line,price,innate,methods in windows:
        first = max(1,price[0])
        turns = range(first,min(7,first+2)+1)
        for turn in turns:
            all_hits = [0]*6
            fast_hits = [0]*6
            # The two timing cases are immediate removal and removal after
            # equip resolves. A prepared activation can work in either case.
            for oid,(mode,kind,setup,fee,covers,benefit) in sorted(methods.items()):
                prepared = mode!="hand"
                coverage = covers & ~innate
                info = results.setdefault(oid,dict(mode=mode,benefit=benefit,fee=fee[0],
                                                     setup=setup[0] if prepared else 0,targets={}))
                info["targets"][leader["card_name"]] = [name for flag,name in CHALLENGES if coverage & flag]
                if prepared and turn<2:
                    continue
                hit = 0
                for i in positions[oid]:
                    hit |= hands[turn-int(prepared)][i]
                if prepared:
                    hit &= payment(turn-1,setup,kind,None,True)
                joint = price[0]+fee[0], tuple(sorted(price[1]+fee[1]))
                other = ("" if prepared else kind) if fee[0] else None
                hit &= payment(turn,joint,line,other,prepared,oid if oid in makers else None)
                if not hit:
                    continue
                for j,(flag,_) in enumerate(CHALLENGES):
                    if not coverage & flag:
                        continue
                    for k in ((3+j,) if mode=="equip" else (j,3+j)):
                        all_hits[k] |= hit
                        if fee[0]<=2:
                            fast_hits[k] |= hit
            # One consistently usable library slot is the reference unit.
            # The actual deal masks include the optional opening redraw.
            factor = size/((7+turn)*len(turns)*len(windows)*6*mana.TRIALS)
            units += sum(x.bit_count() for x in all_hits)*factor
            quick += sum(x.bit_count() for x in fast_hits)*factor
            hits = [(all_hits[j].bit_count()+all_hits[j+3].bit_count())/(2*mana.TRIALS) for j in range(3)]
            records.append(dict(leader=leader["card_name"],turn=turn,destroy=hits[0],exile=hits[1],sweep=hits[2]))
    return dict(cards=results,windows=records,trials=mana.TRIALS,units=round(units,6),cheap=round(quick,6))
