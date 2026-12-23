"""On-curve mana saved by a commander's recurring generic discount.

The same kept deal, land choices and follow-up cards are tested at both
prices. This estimates spell capacity, never assigns a discount to casting
the commander itself, and does not change the printed mana-base test.
"""
from functools import lru_cache
from itertools import combinations
import re

from . import discount_lands, mana_base as mb
from .mana_support import COLORS


_DISCOUNT = re.compile(
    r"^(?:([a-z]+(?: and [a-z]+)?) )?spells you cast cost \{([1-9]\d*|x)\} less to cast([^\n]*)$", re.M)
_EXTRA = re.compile(
    r"\bas an additional cost\b|\bcast (?:it|this spell) only\b|\bspree\b|choose \w+ or more\b|"
    r"\btarget\b|\bunless\b|\bonly if\b|\bif you control\b|\bdiscard a card\b|"
    r"\bcosts? [^.\n]*less to cast|additional cost to cast|this spell can't be cast")


@lru_cache(maxsize=2048)
def _rule(text, name, power):
    if "less to cast" not in text or re.search(r"level \d| // |choose a (?:color|creature type)", text):
        return
    rule = _DISCOUNT.search(text)
    if not rule:
        return
    terms, number, suffix = rule.groups()
    if number == "x":
        subject = re.fullmatch(r", where x is ([^.]+?)(?:'s|’s) power\.", suffix)
        if (not power.isdecimal() or not subject or
                subject[1] not in (name, name.split(",")[0], "this creature")):
            return
        number = power
    elif suffix != ".":
        return
    if int(number):
        return tuple(terms.split(" and ")) if terms else (), int(number)


def _eligible(card, terms):
    # Printed front cost only. A modal spell used as a land cannot also be
    # drawn in the spell slots. Target availability and X costs are separate.
    line = (card.get("type_line") or "").lower()
    if (" // " in line or "land" in line.split() or "aura" in line.split()
            or card.get("layout") in ("split", "adventure", "modal_dfc", "prototype")):
        return False
    if _EXTRA.search((card.get("text") or "").lower()):
        return False
    if not terms:
        return True
    for term in terms:
        if term in COLORS:
            if COLORS[term] in (card.get("colors") or ()):
                return True
        elif term in line.split() or (term=="noncreature" and "creature" not in line.split()):
            return True
    return False


def reduce_price(cost, amount):
    # The number of generic symbols that can disappear is bounded by
    # total cost less all colored, hybrid and explicit colorless symbols.
    total, pips = cost
    return max(len(pips),total-amount), pips


def _opportunities(spells, payment, active, after):
    one, two = 0, 0
    for a in spells:
        one |= a[0] & payment(a[after])
    for a,b in combinations(spells,2):
        both = active & a[0] & b[0] & ~two
        if both:
            left, right = a[after], b[after]
            two |= both & payment((left[0]+right[0],tuple(sorted(left[1]+right[1]))))
    return one & active, two & active


def _measure(leader, rule, size, inputs):
    price = mb.cost(leader.get("mana_cost") or "")
    if not price or not 1<=price[0]<=6:
        return
    terms, cut = rule
    turn = price[0]+1
    lands, slots = inputs
    if len(slots)+len(lands)!=size:
        return
    hands = mb._hands(size,len(lands))
    spells = []
    targets = set()
    for slot,card in slots:
        full = mb.cost(card.get("mana_cost") or "")
        if not full or not _eligible(card, terms):
            continue
        reduced = reduce_price(full,cut)
        if full==reduced or reduced[0]>turn:
            continue
        spells.append((hands[turn][slot],full,reduced))
        targets.add(card["oracleId"])
    if not spells:
        return
    active, pay = discount_lands.sequence(lands,hands,price,leader["type_line"].lower())
    if not active:
        return
    one, two = _opportunities(spells,pay,active,1)
    extra, pair = _opportunities(spells,pay,active,2)
    # First spell newly payable, or one spell instead of two before the
    # discount. Overlap is counted once even if both improve.
    gain = (extra & ~one) | (pair & ~two)
    if not gain:
        return
    def rate(mask):
        return round(mask.bit_count()/mb.TRIALS,8)
    return dict(commander=leader["oracleId"],turn=turn,discount=cut,targets=sorted(targets),
                active=rate(active),one=rate(one),two=rate(two),oneReduced=rate(extra),
                twoReduced=rate(pair),gain=rate(gain),trials=mb.TRIALS)


def estimate(cards, commanders, size):
    """Only the best single resolved commander. Never stack partners."""
    if size not in (98,99):
        return
    inputs = best = None
    for leader in sorted(commanders,key=lambda c:c.get("oracleId") or ""):
        if " // " in leader.get("type_line","") or leader.get("layout") in ("modal_dfc","transform","split"):
            continue
        rule = _rule((leader.get("text") or "").lower(), leader["card_name"].lower(), str(leader.get("power")))
        if not rule:
            continue
        if inputs is None:
            lands,rocks,_,_ = mb._inputs(cards)
            inputs = lands, mb._nonland_slots(cards,lands,rocks)
        result = _measure(leader,rule,size,inputs)
        if result and (not best or result["gain"]>best["gain"]):
            best = result
    return best
