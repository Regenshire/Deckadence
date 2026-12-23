"""Commander interactions that require another card, an opponent or an attack."""
from dataclasses import dataclass
from functools import lru_cache
from math import ceil, comb
import re

from . import spell_modes


@dataclass(frozen=True)
class Match:
    reason: str
    access: float
    pressure: bool = False
    exchange: float = 0.
    target: bool = False


def exchanges_artifacts(text):
    return bool(re.search(r"(?:^|\n|[:.,] )discard (?:up to |a |one |two |three |your hand)", text)
                and re.search(r"sacrifice an artifact\. if you do, return target artifact card "
                              r"from your graveyard to the battlefield", text))


@lru_cache(maxsize=512)
def _available(size, lands, mana, other=0, early=False):
    """Mana and any required second card given one known card by turn seven.

    A non-hasty attacker must arrive a turn earlier. For a graveyard exchange
    the other card is from the opposite resource group, never the held card.
    No colors, ramp, tutors, blocks or opponent choices are assumed.
    """
    draws = 12 if early else 13
    if size <= draws or mana > draws - 6:
        return 0.
    spells = size - 1 - lands
    ways = 0
    for k in range(ceil(mana), min(draws, lands)+1):
        hits = comb(spells, draws-k)
        if other:
            hits -= comb(spells-other, draws-k)
        ways += comb(lands, k)*hits
    return (draws+1)/14 * ways/comb(size-1, draws)


def exchange_ready(size, lands, mana, fuel, targets, turn=6):
    """Chance to see both sides and commander mana on natural draws by the specified turn."""
    draws = 7 + turn
    if size < draws or mana > turn:
        return 0.
    spells = size - lands
    ways = 0
    for k in range(ceil(mana), min(lands, draws)+1):
        n = draws-k
        ways += comb(lands, k) * (comb(spells, n) - comb(spells-fuel, n) -
                                  comb(spells-targets, n) + comb(spells-fuel-targets, n))
    return ways / comb(size, draws)


def _front(card):
    return (card.get("faces_json") or [card])[0]


def _text(card):
    face = _front(card)
    return (face.get("oracle_text") or face.get("text") or "").lower()


def _artifact_slots(rows, cost):
    expendable, targets = set(), set()
    for i, card, mv, line, text in rows:
        if "artifact" not in line:
            continue
        # Sacrificing an artifact to its own activated ability cannot pay a
        # second cost. Look for benefits already gained on entry or on death.
        if mv < cost and re.search(
                r"when this (?:creature|artifact) (?:dies|enters|is put into a graveyard from the battlefield)", text):
            expendable.add(i)
        elif mv > cost and ("creature" in line or re.search(
                r"when this artifact enters|draw (?:two|three|four) cards|"
                r"whenever [^\n.]*add an additional", text)):
            targets.add(i)
    return expendable, targets


def _combat(text, line, power, threshold):
    """Return the condition, whether it applies pressure and whether an attack needs a prior turn."""
    if threshold:
        # A choice to lose life, damage to oneself and damage only to creatures
        # cannot be treated as reliable ways to meet a player's life-loss check.
        if "villainous choice" not in text and "at random" not in text and "unless" not in text and (
                any(int(n) >= threshold for n in re.findall(
                    r"(?:each opponent|target opponent|that player) loses (\d+) life", text))
                or any(int(n) >= threshold for n in re.findall(
                    r"deals? (\d+) damage to (?:each opponent|each player|any target|target player)", text))):
            return "Opponent life loss if the effect resolves", True, False
        if "creature" in line and "defender" not in text and power.isdecimal() and int(power) >= threshold:
            printed = re.search(r"(?:^|\n|, )(?:flying|menace|trample|shadow|myriad|[a-z]+walk)(?:[,\n ]|$)", text)
            if printed or re.search(r"\bit can.t be blocked this turn|this creature can.t be blocked", text):
                return "Life-loss threshold if combat damage connects", True, not bool(
                    re.search(r"(?:^|\n|, )haste(?:[,\n ]|$)", text))
    return None


def conditional(cards, leaders):
    """One best supported role per library slot. Use rules text, never identity or title."""
    source = []
    for leader in leaders:
        text = _text(leader)
        cost = _front(leader).get("mana_value")
        if cost is None:
            continue
        exchange = exchanges_artifacts(text)
        forced = ("goad" in text and ("suspect" in text or "creatures an opponent controls deal combat damage" in text))
        life = re.search(r"if an opponent lost (\d+) or more life this turn", text)
        enchanted = "enchanted by an aura you control attack" in text
        if exchange or forced or life or enchanted:
            source.append((cost, text, exchange, forced, int(life[1]) if life else 0, enchanted))
    if not source:
        return {}
    rows, size, lands = [], 0, 0
    for i, card in enumerate(cards):
        if card["role"] != "main":
            continue
        size += card["quantity"]
        front = _front(card)
        line = (front.get("type_line") or "").lower().split(" // ")[0]
        if "land" in line.split():
            lands += card["quantity"]
            continue
        mv = spell_modes.minimum(front)
        if mv is not None and "{X}" not in (front.get("mana_cost") or ""):
            rows.append((i, card, mv, line, _text(card)))
    result = {}

    def add(i, match):
        if match.access > 0 and (i not in result or result[i].access < match.access):
            result[i] = match

    for cost, leader, exchange, forced, threshold, enchanted in source:
        if exchange:
            fuel, targets = _artifact_slots(rows, cost)
            if fuel and targets:
                ready = exchange_ready(size, lands, cost, sum(cards[j]["quantity"] for j in fuel),
                                        sum(cards[j]["quantity"] for j in targets))
                for slots, others, reason in (
                        (fuel, targets, "Sacrifice after entry value or for a death trigger"),
                        (targets, fuel, "Discard first, then trade a separate artifact for this card")):
                    count = sum(cards[j]["quantity"] for j in others)
                    for i in slots:
                        threat = i in targets and "Creature" in _front(cards[i])["type_line"]
                        add(i, Match(reason, _available(size, lands, cost, count, early=True),
                                     threat, ready, i in targets))
        for i, card, mv, line, text in rows:
            power = str(_front(card).get("power") or "")
            found = _combat(text, line, power, threshold)
            if forced:
                if "all attacking creatures and goad them" in text and "opponent's turn" in text:
                    found = ("Redirect opposing attackers with goad", True, False)
                elif (re.search(r"\bgoad (?:all|each|up to|target|it\b)|\bis (?:also )?goaded\b", text)
                        and not re.search(r"goad (?:target|each|all) creatures? you control", text)):
                    spread = bool(re.search(r"goad (?:each|all)|for each opponent, goad|"
                                            r"whenever [^.\n]*attacks, goad|is goaded", text))
                    found = ("Goad if opposing creatures can attack elsewhere", spread, False)
                elif "suspect target creature an opponent controls" in text and "suspected creatures" in leader:
                    found = ("Suspect before the commander's attack", False, False)
                elif "creatures attack one of your opponents" in text:
                    found = ("Benefits when another player is attacked", False, False)
            if enchanted and "aura" in line and re.search(r"\benchant creature(?! card)", text):
                if ("is goaded" in text or "enchanted creature attacks" in text) and "can't attack" not in text:
                    found = ("Aura on an attacking creature", "is goaded" in text, False)
            if threshold and "artifact creature token" in leader:
                afflict = re.search(r"artifact creatures you control have afflict (\d+)", text)
                if (afflict and int(afflict[1]) >= threshold) or "artifact creatures you control have myriad" in text:
                    found = ("Attack with the commander's artifact tokens", True, False)
            if ("villainous choice" in leader and "villainous choice" in text
                    and "face that choice an additional time" in text):
                found = ("Repeats an opponent's choice", False, False)
            if found:
                reason, pressure, early = found
                add(i, Match(reason, _available(size, lands, max(cost, mv), early=early), pressure))
    return result
