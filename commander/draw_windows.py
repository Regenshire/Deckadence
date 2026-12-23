"""Repeated draw after a funded cast in a four-seat Commander game.

Two explicit table scenarios stress different triggers. Nothing here estimates
how often opponents take these actions. Never feed extra cards back into the
deals or spend one opening on several engines.
"""
from collections import defaultdict
from functools import lru_cache
from typing import NamedTuple
import re

from . import mana_lands as ml
from .resource_roles import rules


class Income(NamedTuple):
    trigger: str
    quiet: int
    busy: int
    tax: int = 0
    upkeep: int = 0
    tap: bool = False


# One turn for each of three opponents. In the first test they each cast
# one spell (two noncreatures and one creature) with one spare mana each.
# In the second they each cast two (one of each), use all their mana, and
# one opponent draws a second card. No attacks, searches or optional gifts.
_EVENTS = {
    "casts a spell": (3,6),
    "casts a noncreature spell": (2,3),
    "casts their first noncreature spell each turn": (2,3),
    "casts their second spell each turn": (0,3),
    "draws a card": (3,4),
    "draws their second card each turn": (0,1),
    "attacks you with two or more creatures, draws their second card each turn, or casts their second spell each turn": (0,4),
}
_TRIGGER = re.compile(
    r"whenever an opponent (.+?), (?:put a \+1/\+1 counter on [^.,]+ and )?"
    r"(?:you )?(?:may )?draw (a card|two cards)"
    r"(?: unless that player pays \{(\d+|x)\}(, where x is this creature.s power)?)?\.")
_TAP = re.compile(
    r"\{t\}: put a ([a-z]+) counter on [^.,]+, then draw a card for each \1 counter on [^.]+\.")


@lru_cache(maxsize=2048)
def identify(line, text, power):
    if not ({"creature","enchantment","artifact"} & set(line.split())) or "draw" not in text:
        return
    clean = rules(text)
    if re.search(r"additional cost to cast|cast this spell only|enters (?:the battlefield )?tapped|"
                 r"skip your draw step|you can.t draw|you can.t cast|as an additional cost", clean):
        return
    rent = 0
    if "cumulative upkeep" in clean:
        paid = re.search(r"^cumulative upkeep \{(\d+)\}\s*$",clean,re.M)
        if not paid or not 1<=int(paid[1])<=7:
            return
        rent = int(paid[1])
    for sentence in clean.splitlines():
        sentence = sentence.strip()
        if ("creature" not in line.split() and "artifact" in line.split() and _TAP.fullmatch(sentence)
                and not rent):
            return Income("Tap for one card, then two after untapping",1,1,tap=True)
        m = _TRIGGER.fullmatch(sentence)
        if not m or m[1] not in _EVENTS:
            continue
        quiet,busy = _EVENTS[m[1]]
        amount = 2 if m[2]=="two cards" else 1
        if m[3]=="x":
            if not m[4] or not power.isdecimal() or not int(power):
                continue
            tax = int(power)
        else:
            tax = int(m[3] or 0)
        if m[3] is not None and tax<=0:
            continue
        if tax==1:
            quiet = 0
        return Income("An opponent "+m[1],quiet*amount,busy*amount,tax,rent)


def _best(options):
    """Prefer the largest surplus per deal. Overlapping alternatives are exclusive."""
    covered = cards = 0
    for amount, possible in sorted(options,reverse=True):
        if amount<=0:
            break
        cards += amount * (possible & ~covered).bit_count()
        covered |= possible
    return cards / ml.TRIALS


def measure(tests, slots, rocks, hands, solver, permissions):
    candidates = []
    for card,price,_,line,choices in tests:
        if choices or card.get("layout") in ("split","modal_dfc","adventure","prototype"):
            continue
        face = (card.get("faces_json") or [card])[0]
        text = (face.get("oracle_text") or face.get("text") or "").lower()
        role = identify(line,text,str(face.get("power") or ""))
        if role:
            candidates.append((card,price,line,role))
    if not candidates:
        return None
    positions = defaultdict(list)
    for i,card in slots():
        positions[card["oracleId"]].append(i)
    solve,permits = solver
    options = [[],[]]
    rows = {}
    for card,price,line,role in candidates:
        key = card["oracleId"]
        if key in rows:
            continue
        commander = card["role"] in ("commander","partner")
        if not commander and not positions[key]:
            continue
        allowed = permissions(rocks,price[0],line)
        def available(turn):
            seen = ml.FULL if commander else 0
            for pos in positions[key]:
                seen |= hands[turn][pos]
            return seen & solve(price,key,allowed,"legendary" in line.split(),permits(line),turn)[2]

        # Commit by turn five for two rotations, or by turn six for one.
        # Use a land already present before the next draw and land drop to
        # pay cumulative upkeep. No other spell shares the maintenance mana.
        early = available(5)
        late = available(6) & ~early
        repeat = early
        if role.upkeep:
            repeat &= solve((role.upkeep,()),None,(),False,0,5)[0]
        row = dict(leader=commander,trigger=role.trigger,tax=role.tax,upkeep=role.upkeep,
                   byFive=early.bit_count()/ml.TRIALS, bySix=(early|late).bit_count()/ml.TRIALS,
                   repeat=repeat.bit_count()/ml.TRIALS,tap=role.tap)
        for j,(name,amount) in enumerate((("quiet",role.quiet),("busy",role.busy))):
            # First draw replaces the engine. Score only the remaining cards.
            second = 2 if role.tap else amount
            one, two = max(0,amount-1), max(0,amount+second-1)
            options[j].extend(((one,late | (early & ~repeat)), (two,repeat)))
            row[name] = amount+second
        rows[key] = row
    if not rows:
        return None
    quiet,busy = map(_best,options)
    return dict(cards=rows,quiet=quiet,busy=busy,extra=(quiet+busy)/2,trials=ml.TRIALS)
