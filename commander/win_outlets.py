"""Match recorded resource loops to separate, usable finishers.

These are early progress roles. They never change the combo catalog, the
named-card count or the setup shown in the combo dialog.
"""
from collections import defaultdict
import re


MANA = "Colorless mana into repeatable damage"
DEATH = "Sacrifice tokens to drain each opponent"
RECOVER = "Mill and return a drain effect with creature counters"
STORM = "Repeat casts to mill opponents with storm"
POWER = "Increase power to copy a draw spell with buyback"
POWER_DAMAGE = "Increase power to repeat damage with buyback"


def _text(c):
    return (c.get("text") or "").lower()


def _damage(c):
    """Unlimited colorless mana must pay both the spell and the activations."""
    cost = c.get("mana_cost") or ""
    if not re.fullmatch(r"(?:\{(?:X|\d+)\})+", cost) or "Artifact" not in c.get("type_line", ""):
        return False
    t = _text(c)
    if re.search(r"activate only|only once|can't target|as an additional cost|if you control", t):
        return False
    # Sacrifice on resolution allows holding priority. Sacrifice as a cost,
    # a tap symbol, or a non-player target would prevent this line.
    if re.search(r"(?m)^\{\d+\}: this artifact deals [1-9]\d* damage to any target\.(?: sacrifice this artifact\.)?$", t):
        return True
    return ("{X}" in cost and "enters with x +1/+1 counters on it" in t
            and re.search(r"(?m)^remove a \+1/\+1 counter from this creature: it deals [1-9]\d* damage to any target\.$", t)
            is not None)


def _drain(c):
    return bool(re.search(
        r"(?m)^whenever (?:another |a )creature(?: or artifact)? you control "
        r"(?:dies|is put into a graveyard from the battlefield), each opponent loses [1-9]\d* life\.$",
        _text(c)) and "only once" not in _text(c))


def _recover(leaders, outlets, main):
    """The loop supplies both costs. The drain may still be in the library."""
    return any(re.search(
        r"(?m)^\{3\}, remove three counters from among creatures you control: mill three cards, "
        r"then return a permanent card with mana value 3 or less from your graveyard to the battlefield\.", _text(c))
        for c in leaders) and any(
            (main[k].get("mana_value") or 99) <= 3
            and re.search(r"\b(?:creature|artifact|enchantment)\b", main[k].get("type_line", "").lower())
            for k in outlets)


def _storm(c):
    t = _text(c)
    return ("Instant" in c.get("type_line", "") and re.search(
        r"(?m)^target player mills (?:one|two|three|four|five|\d+) cards?\.\nstorm\b", t)
        and "as an additional cost" not in t)


def _boost(c, deficit):
    if not re.search(r"\b(?:Instant|Sorcery)\b", c.get("type_line", "")):
        return False
    t = _text(c)
    gain = re.match(r"target creature gets \+(\d+)/\+\d+ until end of turn\.", t)
    return bool(gain and int(gain[1]) >= deficit and " // " not in c["type_line"]
                and not re.search(r"\bif |only if|as an additional cost|cast this spell only", t))


_NUMBERS = ("zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten")
_THRESHOLD = re.compile(r"(?:with power |has (?:a )?power of )(\w+) or greater\.?$", re.I)


def power_required(line):
    """Spellbook can attach the same condition to a piece or the whole line."""
    return any(_THRESHOLD.search(rule) for rule in line.get("prerequisites") or ()) or any(
        _THRESHOLD.search(rule) for p in line.get("pieces", ()) for rule in p.get("states") or ())


def _power_loop(states, leaders, first, main, line):
    pre = line.get("prerequisites") or ()
    if len(states) + len(pre) != 1 or len(first) != 2:
        return
    if states:
        oid, rule = states[0]
        leader = next((c for c in leaders if c["oracleId"] == oid), None)
        threshold = _THRESHOLD.fullmatch(rule)
    else:
        rule = pre[0]
        threshold = _THRESHOLD.search(rule)
        if not threshold:
            return
        subject = rule[:threshold.start()].strip().casefold()
        ids = {p.get("oracleId") for p in line["pieces"]}
        leader = next((c for c in leaders if c["oracleId"] in ids and
                       subject in (c["card_name"].casefold(), c["card_name"].split(",")[0].casefold())), None)
    if not leader or not threshold or not str(leader.get("power")).isdigit():
        return
    if "instant and sorcery spells you cast cost {x} less to cast" not in _text(leader):
        return
    number = threshold[1].lower()
    if not number.isdecimal() and number not in _NUMBERS:
        return
    needed = int(number) if number.isdecimal() else _NUMBERS.index(number)
    deficit = needed - int(leader["power"])
    if deficit <= 0:
        return
    boosts = {k for k, c in main.items() if k not in first and _boost(c, deficit)}
    if not boosts:
        return
    results = set(line.get("results") or ())
    if "Infinite damage" in results:
        # Match a reusable spell whose generic buyback is completely
        # covered by the reduction. Its colored cost still has to be paid.
        for k in first:
            c = main[k]
            t = _text(c)
            cost = re.fullmatch(r"(?:\{(\d+)\})?(\{[WUBRG]\})", c.get("mana_cost") or "")
            buy = re.search(r"buyback \{(\d+)\}", t)
            if (cost and buy and int(cost[1] or 0) + int(buy[1]) <= needed
                    and "damage to any target." in t and cost[2] == line.get("mana")):
                yield (POWER_DAMAGE, first, boosts, ("Damage spell, mana engine or tutor", "Power boost or tutor"),
                       f"Raise the commander's power to {needed}. Keep the mana engine in play and pay {cost[2]} "
                       "for the damage spell with buyback. Use the mana from each cast to pay for the next one.")
                return
    if "Infinite card draw for any number of players" not in results:
        return
    # Verify repeatable payment. The copy must be able to target an opponent
    # for the draw and the controller for Treasures at the same time.
    copies = [main[k] for k in first if "copy target instant or sorcery spell. you may choose new targets" in _text(main[k])]
    draw = [main[k] for k in first if "choose two" in _text(main[k])
            and "target player draws two cards." in _text(main[k])
            and "target player creates two treasure tokens." in _text(main[k])]
    if len(copies) != 1 or len(draw) != 1 or copies[0] is draw[0]:
        return
    buyback = re.search(r"buyback \{(\d+)\}", _text(copies[0]))
    cost = re.fullmatch(r"(?:\{(\d+)\})?((?:\{[WUBRG]\})+)", copies[0].get("mana_cost") or "")
    if not buyback or not cost or max(0, int(buyback[1]) + int(cost[1] or 0) - needed) + cost[2].count("{") > 2:
        return
    mana = line.get("mana") or ""
    yield (POWER, first, boosts, ("Draw spell, buyback copy or tutor", "Power boost or tutor"),
           f"Raise the commander's power to {needed} before casting both spells. "
           + (f"The first cycle needs {mana} after the boost. " if mana else "")
           + "Keep the original on the stack. Make two Treasures for yourself and make an opponent "
             "draw with each copy. Use the Treasures to pay for the next copy with buyback.")


def _matches(line, leaders, main):
    pieces = line.get("pieces") or ()
    if (not 2 <= len(pieces) <= 3 or line.get("wrongZone") or line.get("requires")
            or line.get("missing") or line.get("setupRequirement")
            or line.get("pairType") == "opponent" or line.get("extraSpell")
            or any(p.get("quantity", 1) != 1 or p.get("zones") not in (["H"], ["B"]) for p in pieces)):
        return
    ids = {p.get("oracleId") for p in pieces}
    first = ids & main.keys()
    if not first or len(ids) != len(pieces) or not ids - first <= {c["oracleId"] for c in leaders}:
        return
    results = set(line.get("results") or ())
    states = [(p["oracleId"], state) for p in pieces for state in p.get("states") or ()]
    if states or line.get("prerequisites"):
        if power_required(line):
            yield from _power_loop(states, leaders, first, main, line)
        return

    if "Infinite colorless mana" in results:
        outlets = {k for k, c in main.items() if k not in ids and _damage(c)}
        if outlets:
            yield (MANA, first, outlets, ("Mana loop piece or tutor", "Damage outlet or tutor"),
                   "Assemble the full mana loop first. Spend the mana on a large X spell or repeated damage activations. "
                   "For sacrifice on resolution, hold priority and activate enough times before the first resolves.")
        if ({"Infinite death triggers", "Infinite creature tokens", "Infinite creature sacrifice triggers"} <= results
                and any("sacrifice this token: add {c}" in _text(main[k]) for k in first)):
            drains = {k for k, c in main.items() if k not in ids and _drain(c)}
            if drains:
                yield (DEATH, first, drains, ("Token loop piece or tutor", "Drain effect or tutor"),
                       "Assemble the token loop and put the drain effect into play. "
                       "Sacrifice the tokens you control to make each opponent lose life.")
                if (len(first) == 2 and "Infinite +1/+1 counters on a creature" in results
                        and _recover(leaders, drains, main)):
                    # Require both actual pieces or searches, in distinct
                    # slots. The commander can supply the later outlet.
                    a, b = sorted(first, key=lambda k: (main[k]["card_name"], k))
                    yield (RECOVER, {a}, {b}, ("First loop piece or tutor", "Second loop piece or tutor"),
                           "With both pieces and your commander in play, spend three mana and remove three "
                           "creature counters per activation. Mill until you can return the drain effect, "
                           "then sacrifice more tokens. Cast the drain effect normally if it is in hand.")

    # Spell copies and magecraft triggers alone never increase storm count.
    if "Infinite storm count" in results:
        finish = {k for k, c in main.items() if k not in ids and _storm(c)}
        if finish:
            yield (STORM, first, finish, ("Casting loop piece or tutor", "Storm mill spell or tutor"),
                   "Assemble every piece and pay for the initial loop. Repeated casts build storm. "
                   "Keep mana for the separate mill spell, including its colored cost. "
                   "Split the copies among opponents. They lose when they try to draw from empty libraries.")


def packages(snapshot, leaders, main):
    """Combine sources with identical finishers. Never sum overlapping draws."""
    groups = defaultdict(set)
    for line in snapshot.get("combos", {}).get("included", ()):
        for name, first, second, labels, note in _matches(line, leaders, main):
            groups[name, frozenset(second), labels, note].update(first)
    for (name, second, labels, note), first in sorted(groups.items(), key=lambda row: (row[0][0], sorted(row[0][1]), row[0][3])):
        yield name, first, set(second), labels, note


def explanations(snapshot, leaders, main, selected):
    """Retain complete combinations rather than implying every alternative is required."""
    if selected not in (MANA, DEATH, STORM, POWER, POWER_DAMAGE, RECOVER):
        return []
    cards = {**main, **{c["oracleId"]: c for c in leaders}}
    descriptions = {}
    for line in snapshot.get("combos", {}).get("included", ()):
        for name, _, second, _, note in _matches(line, leaders, main):
            ids = {p["oracleId"] for p in line["pieces"]}
            # The drain path already lists the actual finisher. The
            # commander can find that card later from the library.
            if name == RECOVER:
                second = {k for k, c in main.items() if k not in ids and _drain(c)
                          and (c.get("mana_value") or 99) <= 3}
                ids.update(c["oracleId"] for c in leaders if "remove three counters from among creatures you control" in _text(c))
            pieces = sorted(cards[k]["card_name"] for k in ids)
            outlets = sorted(main[k]["card_name"] for k in second)
            mana = line.get("mana") or ""
            key = (selected != name, name, tuple(pieces), tuple(outlets), mana)
            descriptions[key] = dict(name=name, pieces=pieces, outlets=outlets,
                                     mana=mana, selected=name == selected, condition=note)
    return [descriptions[k] for k in sorted(descriptions)]
