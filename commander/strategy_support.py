"""Estimate support from complementary rules on the commander and library cards."""
from functools import lru_cache
from math import comb
import re

from .conditional_support import exchanges_artifacts
from .mana_support import usable
from . import draw_pressure, engine_routes, finish_windows, resource_roles, spell_modes


@lru_cache(maxsize=1024)
def land_access(size, lands, cost, early):
    """Mana access by turn seven, holding this card, allowing one other early ramp card."""
    if cost > 8 or size < 15 or lands >= size or early > size - 1 - lands:
        return 0.
    hits = 0
    nonlands = size - 1 - lands
    for k in range(min(13, lands) + 1):
        budget = min(k, 7)
        choices = comb(nonlands, 13-k)
        if budget >= cost:
            hits += comb(lands, k) * choices
        elif early and budget >= 2 and budget + 1 == cost:
            hits += comb(lands, k) * (choices - comb(nonlands-early, 13-k))
    return hits / comb(size-1, 13)


REPEAT_ATTACK = "Extra combat for another attack trigger"


def _repeatable_attack(leader):
    text = (leader.get("text") or "").lower()
    name = (leader.get("card_name") or "").split(" // ")[0].lower()
    subjects = {"this creature",name,name.split(",")[0]}
    for clause in text.splitlines():
        line = clause.split(" — ",1)[-1]
        if re.search(r"first time|only once|only during (?:the |your )?first combat",line):
            continue
        if line.startswith("whenever you attack,"):
            return True
        if any(line.startswith((f"whenever {s} attacks,",f"whenever {s} enters or attacks,"))
               for s in subjects if s):
            return True
    return False


def _another_attack(facts):
    text = facts["rules"]
    if "additional combat phase" not in text or finish_windows.opponent_combat(text):
        return False
    # Some effects untap only a specific creature or tribe. Do not assume
    # that an arbitrary commander can join the second combat.
    if not re.search(r"untap (?:all (?:other |attacking )?creatures(?: you control| that attacked|\b[.,])|target creature|"
                     r"them\b)",text):
        return False
    if "untap them" in text and "target creatures" not in text:
        return False
    return not re.search(r"only (?:it|this creature) can attack",text)


def _multi_attack(facts):
    # Myriad and tokens entering tapped and attacking are never declared
    # as attackers. Look for bodies available for a later declaration.
    text = facts["rules"]
    if re.search(r"(?m)^(?:[a-z ]+, )*melee(?:\b|$)|creatures you control have melee",text):
        return True
    for clause in text.splitlines():
        if ("tapped and attacking" in clause or "attacking token" in clause or
                re.search(r"(?:opponents?|controller) creates? |(?:target|each) player creates? ",clause)):
            continue
        if "creature token" in clause and ("that's attacking" in clause or "token attacking" in clause):
            continue
        if re.search(r"create [^.\n]*creature tokens\b|create [^.\n]*creature token with haste\b",clause):
            return True
        if re.search(r"for each opponent, (?:you )?create [^.\n]*creature token\b",clause):
            return True
    return False


def _returns_lands(text):
    return re.search(r"return [^.\n]*\bland cards? from your graveyard to the battlefield", text)


def _creature_kind(c,kind,leader_kinds):
    if kind in c["subtypes"]:
        return True
    # Only treat the noun as a creature type when the commander's own
    # creature subtypes establish that. A Shapeshifter alone is insufficient.
    if "creature" not in c["type"] or kind not in leader_kinds:
        return False
    return bool("changeling" in c["keywords"] or re.search(r"(?m)^changeling\b",c["rules"]) or
                ("choose a creature type" in c["rules"] and
                 "this creature is the chosen type in addition to its other types" in c["rules"]))


def multiplies_trigger(card,leaders):
    """A type choice can double a matching commander's printed resource trigger."""
    t=(card.get("text") or "").lower()
    if ("if a triggered ability of another creature you control of the chosen type triggers, "
            "it triggers an additional time." not in t or "choose a creature type" not in t):
        return False
    for leader in leaders:
        if "creature" not in leader["type_line"].lower().split(" // ")[0].split():
            continue
        for clause in (leader.get("text") or "").lower().splitlines():
            if (re.search(r"^whenever [^.\n,]+, (?:you may )?(?:create (?:a |an |two |three )|draw (?:a card|two cards)|add \{)",clause)
                    and "only once" not in clause and "first time" not in clause):
                return True
    return False


def _mechanics(leader):
    """Each active rule describes a possible interaction, never a play instruction."""
    text = (leader.get("text") or "").lower()
    # Intersect subtype names with actual type lines. This also works for new
    # creature types without maintaining lists of commanders or creature types.
    line=leader.get("type_line","").lower().split(" // ")[0]
    leader_kinds=set(line.partition("—")[2].split()) if "creature" in line.split() else set()
    if m:=re.search(r"at the beginning of combat on your turn, each (\w+) creature you control explores\.",text):
        yield ("Explore · "+m[1].title(), lambda c,kind=m[1]: "creature" in c["type"].split()
               and _creature_kind(c,kind,leader_kinds))
    for clause in re.finditer(r"(?:another |other |target |each |nontoken |one or more |whenever an? )"
                              r"([a-z]+(?:s?, (?:and/or )?[a-z]+){0,3}) you control", text):
        for word in clause[1].replace("and/or ", "").split(", "):
            kind = {"dwarves":"dwarf","elves":"elf","wolves":"wolf","mice":"mouse","heroes":"hero",
                    "allies":"ally","foxes":"fox","oxen":"ox"}.get(word,word.removesuffix("s"))
            if kind in {"creature","permanent","land","token","card","player","opponent","spell","source","commander","saga","equipment"}:
                continue
            yield ("Type · "+kind.title(), lambda c, kind=kind: _creature_kind(c,kind,leader_kinds))
    for kind in re.findall(r"\b([a-z]+) permanent spells you cast", text):
        yield ("Type · "+kind.title(), lambda c, kind=kind: kind in c["subtypes"])
    if "sagas you control" in text or "chapter ability of a saga" in text:
        yield "Saga chapters", lambda c: "saga" in c["subtypes"]
    if resource_roles.entry_trigger(leader):
        yield "Repeat the commander's entry trigger", lambda c: resource_roles.blink_creature(c["rules"])
    if "gain offspring" in text:
        yield "Creatures with entry triggers", lambda c: "creature" in c["type"] and bool(re.search(
            r"(?:when|whenever) [^.\n,]*enters(?: the battlefield)?[, ]", c["rules"]))
    threshold = re.search(r"whenever you cast a creature spell, [^\n]*?if that spell's power is (\d+) or greater, draw a card", text)
    if threshold:
        floor = int(threshold[1])
        yield f"Power {floor}+ for a card", lambda c, minimum=floor: "creature" in c["type"].split() and c["power"]>=minimum
    if "base power 1" in text:
        yield "One-power creatures", lambda c: c["power"] == 1
    if "each enchantment card in your hand has miracle" in text:
        yield "Enchantments with miracle", lambda c: "enchantment" in c["type"]
    if "combat damage equal to its toughness" in text:
        yield "Toughness above power", lambda c: "creature" in c["type"] and c["toughness"] > c["power"] >= 0
    if "as though they didn't have defender" in text:
        yield "Attack with defenders", lambda c: "defender" in c["keywords"]
    if "next cast a creature spell" in text and "additional +1/+1 counters" in text:
        yield "Creatures using counters", lambda c: "creature" in c["type"] and (
            "+1/+1 counter" in c["rules"] or "proliferate" in c["rules"])
    if "delirium" in text and "cards from your graveyard" in text:
        yield "Filling the graveyard", lambda c: bool(re.search(
            r"\b(?:surveil \d+|mill (?:a|two|three|four|five|x|\d+)(?: |$)|discard (?:a|two) cards?)", c["rules"]))
    if "whenever an opponent loses life for the first time during each of their turns" in text:
        yield "Life loss on opposing turns", lambda c: bool(re.search(
            r"(?:whenever (?:an opponent|a player)|at the beginning of each (?:player|opponent))[^.\n]*"
            r"(?:loses? [^.\n]*life|damage to)", c["rules"]))
    exchange = exchanges_artifacts(text)
    if "from your graveyard to the battlefield" in text and not exchange:
        limit = re.search(r"creature card with power (\d+) or less from your graveyard", text)
        if limit:
            maximum = int(limit[1])
            yield "Power within reanimation limit", lambda c: "creature" in c["type"] and 0 <= c["power"] <= maximum, True
        elif "return a creature card from your graveyard" in text:
            yield "Reanimate a large creature", lambda c: "creature" in c["type"] and c["mv"] >= 5, True
        elif "return target artifact card from your graveyard" in text:
            yield "Reanimate an artifact", lambda c: "artifact" in c["type"], True
    if "other artifacts you control" in text:
        yield "Artifact support", lambda c: "artifact" in c["type"]
    for kind in re.findall(r"put a ([a-z]+) creature card from among them onto the battlefield", text):
        yield ("Put a "+kind.title()+" onto the battlefield", lambda c, kind=kind: "creature" in c["type"].split() and (kind in c["subtypes"] or "changeling" in c["keywords"]), True)
    if "targets only" in text and "copy that spell" in text:
        yield "Target your own creature", lambda c: c["spell"] and bool(re.search(
            r"\btarget (?:attacking )?creature(?! (?:an opponent|you don.t|card))[^.\n]{0,38}(?:gets? \+|gains?|can.t be blocked)|"
            r"\buntap target creature you control", c["rules"]))
    elif "your second spell each turn" in text or ("whenever you cast a spell" in text and
            "second time this ability has resolved this turn" in text):
        yield "Cheap spells for two-spell turns", lambda c: 0 < c["mv"] <= 2 and not c["x"]
        if "targets a permanent or player" in text:
            yield "Spells that can target a permanent or player", lambda c: c["spell"] and bool(re.search(
                r"\b(?:any target|target (?:nonland |nonbasic |attacking |other )?"
                r"(?:creature|artifact|enchantment|permanent|land|planeswalker|player|opponent|battle)\b(?! (?:card|spell|ability)))", c["rules"]))
    elif "instant or sorcery spell" in text and "cast" in text:
        yield "Instants and sorceries", lambda c: c["spell"]
    if re.search(r"\bcast (?:a )?noncreature spell", text):
        minimum = re.search(r"noncreature spell with mana value (\d+) or greater", text)
        floor = int(minimum[1]) if minimum else 0
        colored = engine_routes.colored_trigger(text)
        yield "Noncreature spells", lambda c: ("creature" not in c["type"] and c["mv"] >= floor
                                               and (not colored or c["card"].get("colors")))
        if engine_routes.cast_damage(text) and "Creature" in leader.get("type_line", ""):
            yield "Draw from noncombat damage", lambda c: engine_routes.draws_on_damage(c["rules"])
    if "for each color among other legendary permanents you control" in text:
        yield "Colors from other legendary permanents", lambda c: (
            "legendary" in c["type"].split() and not c["spell"] and c["card"].get("colors"))
    if _returns_lands(text):
        yield "Lands to recover or reuse", lambda c: bool(re.search(
            r"sacrifice (?:a land|two lands)|whenever a land you control enters|landfall —", c["rules"]))
    if "with {x} in its mana cost" in text:
        yield "X spells", lambda c: c["x"]
    if "proliferate" in text.split("(")[0]:
        yield "Permanents with counters", lambda c: "planeswalker" in c["type"] or bool(re.search(
            r"\b(?:put|enters with) [^.\n]*?counters?\b", c["rules"]))
    if "-1/-1 counters are put" in text:
        yield "Negative counters", lambda c: bool(re.search(
            r"\bblight \d|(?:put|with) [^.\n]*-1/-1 counters?", c["rules"]))
    if "number of opponents you attacked" in text:
        yield "Attacking several players", _multi_attack
    if _repeatable_attack(leader):
        yield REPEAT_ATTACK, _another_attack
    if "number of differently named lands" in text:
        yield "Find lands", lambda c: ("Land search" in c["tags"] and resource_roles.own_land_search(c["rules"]))
        yield "More land drops", lambda c: resource_roles.extra_land(c["rules"]) or bool(re.search(
            r"put [^.\n]*land cards? from your hand onto the battlefield", c["rules"]))
        yield "Different land names", lambda c: resource_roles.named_lands(c["rules"])
    if "until you reveal a creature or planeswalker card" in text:
        yield "High-cost creatures and planeswalkers", lambda c: c["mv"] >= 6 and (
            "creature" in c["type"] or "planeswalker" in c["type"])
        yield "Tokens for transformation", lambda c: bool(re.search(
            r"\bcreate [^.\n]*creature token", c["rules"]))
    if "sacrificed creature's power" in text or "total power of creatures you control" in text:
        yield "High-power creatures", lambda c: c["power"] >= 4
    if "whenever you surveil" in text:
        yield "Surveil", lambda c: "surveil" in c["rules"]
    if "time travel" in text or "suspended card" in text:
        yield "Suspend and time counters", lambda c: bool(re.search(r"\bsuspend\b|time travel|time counters?", c["rules"]))
    if "turned face up" in text or "face-down" in text:
        yield "Face-down cards", lambda c: bool(re.search(r"\b(?:mega)?morph\b|\bdisguise\b|manifest|cloak |face down", c["rules"]))
    if resource_roles.land_reward(text):
        yield "Sacrifice a land", lambda c: resource_roles.land_outlet(c["rules"])
    if resource_roles.land_outlet(text):
        yield "Rewards for sacrificing lands", lambda c: resource_roles.land_reward(c["rules"])
        yield "Reuse sacrificed lands", lambda c: resource_roles.land_reuse(c["rules"])
    if resource_roles.extra_land(text):
        yield "Extra landfall triggers", lambda c: resource_roles.landfall(c["rules"])
    if re.search(r"whenever (?:you cast an? |an? )enchantment\b", text):
        yield "Enchantments", lambda c: "enchantment" in c["type"]
    if "equipment you control" in text or "equipment card from" in text:
        yield "Equipment", lambda c: "equipment" in c["subtypes"]
    if ("cast an artifact spell" in text or "sacrifice two artifacts" in text or
            ("sacrifice an artifact" in text and not exchange)):
        minimum = re.search(r"artifact spell with mana value (\d+) or greater", text)
        threshold = int(minimum[1]) if minimum else 0
        yield "Artifacts", lambda c: "artifact" in c["type"] and c["mv"] >= threshold
    if "artifact creatures you control" in text:
        yield "Artifact creatures", lambda c: ("artifact creature" in c["type"] or
            "artifact creature token" in c["rules"] or resource_roles.assimilates(c["rules"]))
    if "tokens would be created under your control" in text or re.search(
            r"whenever (?:a token|one or more tokens) you control enter", text):
        yield "Creating tokens", lambda c: bool(re.search(
            r"\bcreate (?![^.\n]*for (?:an |each )?opponent)[^.\n]*\b(?:tokens?|treasures?|foods?|clues?)\b|"
            r"\binvestigate\b|\bfabricate \d", c["rules"]))
    if "populate" in text or "creature token you control" in text:
        yield "Creature tokens", lambda c: bool(re.search(r"\bcreate [^.\n]*creature token", c["rules"]))
    if "whenever you sacrifice a creature" in text:
        yield "Creature sacrifice", lambda c: bool(re.search(
            r"sacrifice (?:another |an? |one or more )?creature\b", c["rules"]))
    sides = {d.side for d in draw_pressure.drivers(draw_pressure.front(leader))}
    if sides:
        def draw_match(facts):
            effect = draw_pressure.payoff(facts["card"])
            return effect is not None and effect.side in sides
        yield draw_pressure.GROUP, draw_match
    if "whenever you draw your second card" in text:
        yield "Extra draws", lambda c: "Card draw" in c["tags"]
    if "whenever one or more cards leave your graveyard" in text:
        yield "Reuse the graveyard", lambda c: resource_roles.moves_from_graveyard(c["rules"])
    if "your second spell each turn" in text or "cast a spell from anywhere other than your hand" in text:
        yield "Another cast from a resolved effect", lambda c: bool(re.search(
            r"(?:you may |then )cast (?:it|that (?:card|spell)) without paying its mana cost", c["rules"]))
    if "mana value is odd" in text or "mana value is even" in text:
        odd = "mana value is odd" in text
        yield "Free casts from the library", lambda c: c["mv"] > 0 and c["mv"] % 2 == odd and not c["x"], True


def card_facts(c):
    """The same rules and face conventions for scoring and proposed cards."""
    line = c["type_line"].lower().split(" // ")[0]
    value = c["mana_value"]
    power = str(c.get("power") or "")
    toughness = str(c.get("toughness") or "")
    return dict(card=c, power=int(power) if power.isdecimal() else -1, type=line,
                 toughness=int(toughness) if toughness.isdecimal() else -1,
                 keywords={k.lower() for k in (c.get("keywords") or ())}, subtypes=set(line.partition("—")[2].split()), mv=value,
                 x="{X}" in (c.get("mana_cost") or ""), tags=c.get("roleTags") or {},
                 rules=(c.get("text") or "").lower(), spell="instant" in line or "sorcery" in line)


def matching_rules(commanders):
    """Match a proposed card against the active commander's support rules."""
    rules = [(leader["card_name"], reason, applies)
             for leader in commanders for reason, applies, *_ in _mechanics(leader)]

    def match(card):
        if not rules:
            return []
        facts = card_facts(card)
        return [(leader, reason) for leader, reason, applies in rules if applies(facts)]

    return match


def support(cards, commanders, lands, early_ids, *, payments=None):
    """Map each library slot to the strongest applicable rule, with no stacking."""
    size = sum(c["quantity"] for c in cards if c["role"]=="main")
    by_card, reasons = {}, {}
    early = sum(cards[i]["quantity"] for i in early_ids)
    active = [(leader, leader.get("mana_value"), list(_mechanics(leader)),
               "total power of creatures you control" in (leader.get("text") or "").lower())
              for leader in commanders]
    # A fetch, channel or sacrifice land supplies a real recovery target.
    # Only these land slots get credit, conditional on commander mana.
    recover = [cost for leader,cost,_,_ in active if cost is not None and
               _returns_lands((leader.get("text") or "").lower())]
    sacrifice = [cost for leader,cost,_,_ in active if cost is not None and
                 resource_roles.land_reward((leader.get("text") or "").lower())]
    for i,c in enumerate(cards):
        line = c["type_line"].lower().split(" // ")[0]
        if (recover or sacrifice) and c["role"]=="main" and "land" in line.split():
            text = resource_roles.rules(c.get("text") or "")
            if "sacrifice this land:" in text:
                costs = recover + sacrifice
            elif re.search(r"channel — [^.\n]*discard this card:", text):
                costs = recover
            else:
                continue
            if not costs:
                continue
            # Condition on seeing the land but spending it. Exclude it from
            # both the remaining library and the commander mana budget.
            available = land_access(size, lands-1, int(min(costs)), 0)
            if available:
                by_card[i] = available
                reasons[i] = {"Land sacrifices itself" if sacrifice and "sacrifice this land:" in text
                              else "Land can put itself in the graveyard"}
        value = c.get("mana_value")
        if c["role"]!="main" or "land" in line.split() or value is None:
            continue
        facts = card_facts(c)
        for leader, cost, rules, power_discount in active:
            if cost is None:
                continue
            for reason, matches, *cast_options in rules:
                if not matches(facts):
                    continue
                # An optional third field indicates the commander puts this
                # card into play without requiring its printed mana cost.
                bypass = cast_options and cast_options[0]
                adjusted_cost = max(0, cost - max(facts["power"],0)) if power_discount else cost
                if reason == REPEAT_ATTACK:
                    route = finish_windows.combat_cost(c)
                    if not route or size<14:
                        continue
                    # Conditional on seeing this one physical card by turn
                    # seven, matching the scale used by other support checks.
                    available = finish_windows.extra_attack(size, lands, int(cost), ((*route,1),), 7)*size/14
                    if not available:
                        continue
                else:
                    payment = spell_modes.minimum(c)
                    if payment is None and not bypass:
                        continue
                    if reason == "Reuse the graveyard" and payment is not None:
                        payment = resource_roles.exit_payment(facts["rules"],payment)
                    needed = adjusted_cost if bypass else max(adjusted_cost, payment)
                    sources = early - int(i in early_ids)
                    if payments is not None:
                        sources = usable(cards, payments, i, leader, adjusted_cost, -1 if bypass else payment)
                    available = land_access(size, lands, int(needed), sources)
                by_card[i] = max(by_card.get(i,0), available)
                reasons.setdefault(i, set()).add(reason)
    return by_card, {i:sorted(values) for i,values in reasons.items()}
