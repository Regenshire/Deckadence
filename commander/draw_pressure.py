"""Card-level evidence for extra draws, creature growth and life loss."""
from functools import lru_cache
import re
from typing import NamedTuple

GROUP = "Payoffs for extra draws"


class Effect(NamedTuple):
    side: str
    kind: str
    description: str
    independent: bool = False
    # A payment to make on this draw, excluding later activations.
    payment: int = 0


def front(card):
    """Do not turn an inaccessible back face into a free enabler."""
    face = (card.get("faces_json") or [card])[0]
    return (face.get("oracle_text") or face.get("text") or "").lower()


def payoff(card):
    if (card.get("mana_value") is None or "{X}" in (card.get("mana_cost") or "")
            or card.get("layout") in ("split", "adventure", "modal_dfc")):
        return None
    return classify(front(card))


@lru_cache(maxsize=2048)
def classify(text):
    if "whenever" not in text and "in your hand" not in text and "damage to each opponent equal" not in text:
        return None
    text = re.sub(r"\([^()]*\)", "", text)
    if re.search(r": level \d", text):
        return None
    # Conniving supplies three distinct events. A watcher cannot trigger
    # another watcher merely by mentioning the same keyword.
    team = re.search(r"whenever a creature you control connives, put a \+1/\+1 counter on each (\w+) you control\.", text)
    if team:
        return Effect("connive:"+team[1], "growth",
                      f"Each time a creature you control connives, put a +1/+1 counter on each {team[1].capitalize()} you control.")
    choice = re.search(r"whenever you discard a card, choose one that hasn.t been chosen this turn [^\n]*\n"
                       r"(?:• [^\n]*\n)*?• each opponent loses (\d+) life\.", text)
    if choice:
        return Effect("discard", "life", f"Once each turn when you discard, you can have each opponent lose {choice[1]} life.")
    loss = re.search(r"whenever you discard a card, each opponent loses (\d+) life\.", text)
    if loss:
        return Effect("discard", "life", f"Each opponent loses {loss[1]} life for each card you discard.")
    # The draw must trigger the pressure. Drawing a card after dealing
    # combat damage runs in the opposite direction.
    for m in re.finditer(r"whenever (you draw|an opponent draws) "
                         r"(a card|your second card each turn|their second card each turn), "
                         r"([^.\n]+(?:\. if you do, [^.\n]+)?)", text):
        whose, when, effect = m.groups()
        if re.search(r"\bif (?!you do,)|unless |only if|that player creates|opponent creates|"
                     r"on (?:target|each) creature (?:an opponent|you don't)|target opponent may", effect):
            continue
        side = "you" if whose == "you draw" else "opponent"
        every = when == "a card"
        trigger = ("Each of your draws" if every else "Your second draw each turn") if side == "you" else (
                   "Each opponent's draw" if every else "An opponent's second draw each turn")
        fee = re.match(r"you may pay \{(\d+)\}\. if you do, ", effect)
        if "pay " in effect and not fee:
            continue
        cost = int(fee[1]) if fee else 0
        # Damage and loss of life interact with different prevention effects.
        life = re.search(r"\b(each opponent|that player) loses (\d+) life", effect)
        damage = re.search(r"\bdeals? (\d+) damage to (each opponent|that player)", effect)
        if life or damage:
            target = life[1] if life else damage[2]
            if target == "that player" and side != "opponent":
                continue
            start = ("On each of your draws" if every else "On your second draw each turn") if side == "you" else (
                     "When an opponent draws a card" if every else "On an opponent's second draw each turn")
            result = (target+" loses "+life[2]+" life." if life else
                      "this deals "+damage[1]+" damage to "+target+".")
            return Effect(side, "life" if life else "damage", start+", "+result, every and not cost, cost)
        if re.search(r"create [^.\n]*creature tokens?|create a token that's a copy of [^.\n]*creature", effect):
            result = trigger+" can create a creature token."
            if "copy of another target creature you control" in effect:
                result += " You need another creature to copy."
            return Effect(side, "tokens", result, payment=cost)
        if re.search(r"\+1/\+1 counters? on", effect):
            return Effect(side, "growth", trigger+" can add +1/+1 counters. Combat still needs to connect.", payment=cost)
        counter = re.search(r"put an? (\w+) counter on this", effect)
        if counter:
            ability = re.search(r"((?:\{[0-9wubrgc]+\})+), remove (\w+) "+re.escape(counter[1])+
                                r" counters? from this \w+: create [^.\n]*creature token", text)
            if ability:
                description = (trigger+" can add a counter. To create a creature token, pay "
                               +ability[1].upper()+" and remove "+ability[2]+" counters.")
                return Effect(side, "stored", description)
    if re.search(r"power(?: and toughness)? (?:is|are) (?:each )?equal to the number of cards in your hand|"
                 r"gets? \+\d+/\+\d+ for each card in your hand", text):
        equip = re.search(r"(?:^|\n)equip ((?:\{[0-9wubrgc]+\})+)", text)
        note = "A larger hand increases combat power."
        if equip:
            note += " Equipping a creature costs "+equip[1].upper()+"."
        return Effect("you", "hand", note)
    if re.search(r"deals damage to each opponent equal to the number of lands that player controls", text):
        return Effect("table", "lands", "Each opponent takes damage equal to their land count.", True)
    return None


class Driver(NamedTuple):
    side: str
    detail: str
    payment: int = 0


@lru_cache(maxsize=256)
def drivers(text):
    """Supported draw routes. Opponent-controlled choices do not guarantee draws."""
    if "draw" not in text and "investigate" not in text and "connive" not in text:
        return ()
    result = {}
    for line in re.sub(r"\([^()]*\)", "", text).splitlines():
        if re.search(r"villainous choice|opponents? (?:may|chooses?)|unless |votes? for|at random", line):
            continue
        combat = re.search(r"^at the beginning of combat on your turn, target (\w+) you control "
                           r"gains menace until end of turn\. it connives\.", line)
        if combat:
            detail = f"can make a {combat[1].capitalize()} connive at the start of combat, drawing then discarding a card."
            for side in ("you", "discard", "connive:"+combat[1]):
                result[side] = Driver(side, detail)
        # Observing an opponent's draw does not grant them a draw.
        action = r"(?:^|, |: | and |then |\. |\| )"
        if (re.search(action+r"each player draws (?:a|two|three|x) cards?\b", line)
                or "each player's draw step, that player draws an additional card" in line):
            result["you"] = Driver("you", "can give everyone a draw.")
            result["opponent"] = Driver("opponent", "can give everyone a draw.")
        if re.search(action+r"(?:target|each|an) opponent draws (?:a|two|three|x) cards?\b", line):
            result["opponent"] = Driver("opponent", "can make an opponent draw.")
        if re.search(r"at the beginning of your upkeep, investigate\.", line):
            result["you"] = Driver("you", "can supply a Clue. Pay {2} and sacrifice it to draw.", 2)
        if not re.search(action+r"(?:you (?:may )?)?draw (?:a|two|three|x) cards?\b", line):
            continue
        activation = re.search(r"^((?:\{[\dwubrgc]+\})+)(, \{t\})?(?:, ((?:sacrifice|discard) [^:]+))?: draw (?:a|two|three|an additional) cards?", line)
        if activation:
            cost = sum(int(s) if s.isdecimal() else 1 for s in re.findall(r"\{(\w+)\}", activation[1]))
            desc = "can draw for "+activation[1].upper()
            if activation[2]:
                desc += " and a tap"
            if activation[3]:
                desc += ". You also need to "+activation[3]
            result["you"] = Driver("you", desc+".", cost)
        elif "if you don't cast it" in line:
            result["you"] = Driver("you", "can draw if you skip the free cast.")
        elif "second time this ability has resolved" in line:
            result["you"] = Driver("you", "can draw on its second trigger each turn.")
        elif "combat damage" in line:
            result["you"] = Driver("you", "can draw after combat damage.")
        elif "historic permanent" in line and "enters" in line:
            result["you"] = Driver("you", "can draw when a qualifying historic permanent enters.")
        elif "at the beginning of your end step, draw a card" in line:
            result["you"] = Driver("you", "draws at your end step.")
        else:
            result["you"] = Driver("you", "can provide extra draws when its conditions are met.")
    return tuple(result.values())


def evidence(card, leaders):
    """Name each applicable leader and keep trigger payments out of casting mana."""
    effect = payoff(card)
    if effect is None:
        return None
    sources = []
    for leader in leaders:
        for driver in drivers(front(leader)):
            if driver.side == effect.side and leader.get("mana_value") is not None:
                sources.append(dict(oracleId=leader["oracleId"], name=leader["card_name"],
                                    detail=driver.detail, cost=driver.payment))
    if not sources and not effect.independent:
        return None
    return dict(kind=effect.kind, description=effect.description, independent=effect.independent,
                payment=effect.payment, sources=sources)
