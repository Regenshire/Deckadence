"""Land-only setup timelines for Deck Analysis. Does not alter the power fit."""
from collections import Counter, defaultdict
from functools import lru_cache
from math import ceil, comb
import re

from .conditional_support import conditional, exchange_ready
from .strategy_support import REPEAT_ATTACK, support
from . import damage_pressure, draw_pressure, finish_windows, mana_base, protection, removal, score_faces, saga_timing

TURNS = damage_pressure.TURNS


@lru_cache(maxsize=1024)
def _pieces(size, requirements, draws):
    """Multivariate hypergeometric tail for disjoint Oracle IDs, including multiple copies."""
    if draws < 0 or draws > size or any(need > qty for qty, need in requirements):
        return 0.
    ways = {0: 1}
    for qty, need in requirements:
        more = defaultdict(int)
        for used, count in ways.items():
            for take in range(need, min(draws-used, qty)+1):
                more[used+take] += count * comb(qty, take)
        ways = more
    other = size - sum(qty for qty, _ in requirements)
    return sum(count * comb(other, draws-used) for used, count in ways.items()) / comb(size, draws)


def _hands(spells, drawn, costs, budget, need):
    """Subsets containing one spell, or two separate spells within one mana budget."""
    total = comb(spells, drawn)
    if budget < 0 or drawn < need:
        return 0
    if need == 0:
        return total
    if need == 1:
        return total - comb(spells - sum(q for cost, q in costs if cost <= budget), drawn)
    # Without a playable pair either every card costs more than half the
    # budget, or exactly one costs <= half and the rest cannot pair with it.
    misses = comb(spells - sum(q for cost, q in costs if 2*cost <= budget), drawn)
    for cost, quantity in costs:
        if cost*2 <= budget:
            expensive = spells - sum(q for x, q in costs if x <= budget-cost)
            misses += quantity * comb(expensive, drawn-1)
    return total - misses


@lru_cache(maxsize=2048)
def _mana(size, lands, turn, leader, costs=(), need=0, prior=False, opening=7):
    """Chance of land mana and qualifying cards. A prior commander needs an earlier land drop."""
    draws = opening + turn
    if draws > size or turn - int(prior) < leader:
        return 0.
    hits = 0
    for count in range(leader, min(lands, draws)+1):
        budget = min(count, turn) - (0 if prior else leader)
        ways = _hands(size-lands, draws-count, costs, budget, need)
        # With exactly the required land count, the final draw must be a
        # nonland for the commander to have been affordable one turn ago.
        previous = draws-count if prior and count == leader else draws
        hits += comb(lands, count) * previous * ways
    return hits / (comb(size, draws) * draws)


_cost = saga_timing.fixed_cost


def _land(c):
    return "Land" in c["type_line"].split(" // ")[0].split()


def _combos(snapshot, library, leaders):
    available = Counter()
    zone = Counter()
    for card in library:
        available[card["oracleId"]] += card["quantity"]
    for card in leaders:
        zone[card["oracleId"]] += card["quantity"]
    size, rows, seen = sum(available.values()), [], set()
    for idx, line in enumerate(snapshot["combos"].get("included", ())):
        # A two-name draw probability cannot establish prior casts, a storm
        # threshold or an unresolved board requirement.
        if (line.get("setupRequirement") or line.get("pairType") == "opponent"
                or line.get("missing") or line.get("wrongZone")
                or not line.get("pieces")):
            continue
        needed = Counter()
        for piece in line["pieces"]:
            needed[piece["oracleId"]] += piece.get("quantity", 1)
        remaining = needed - zone
        extra = line.get("extraSpell")
        starters = sum(available[oid] for oid in set(extra["ids"])-needed.keys()) if extra else 0
        quantity = extra.get("quantity", 1) if extra else 0
        if starters < quantity:
            continue
        key = (tuple(sorted(needed.items())), tuple(sorted(extra["ids"])) if extra else (), quantity)
        if key in seen or not remaining or any(available[k] < n for k, n in remaining.items()):
            continue
        seen.add(key)
        requirements = tuple(sorted((available[k], n) for k, n in remaining.items()))
        if extra:
            requirements += ((starters, quantity),)
        rows.append(dict(index=idx, count=sum(remaining.values()) + quantity, inZone=sum(needed.values())-sum(remaining.values()),
                         chances=[_pieces(size, requirements, 7+t) for t in TURNS]))
    return rows


def timeline(snapshot, score):
    """Use only the current list and local evidence. All probabilities are unconditional."""
    cards = snapshot["cards"]
    if not cards or any(not c.get("type_line") or not c.get("oracleId") for c in cards):
        return None
    cards, _ = score_faces.project(cards)
    library = [c for c in cards if c["role"] == "main"]
    leaders = [c for c in cards if c["role"] in ("commander", "partner")]
    size = sum(c["quantity"] for c in library)
    lands = sum(c["quantity"] for c in library if _land(c))
    if not leaders or size + len(leaders) != 100:
        return None
    spells = {i: _cost(c) for i, c in enumerate(cards) if c["role"] == "main" and not _land(c)}
    fixed = {i for i, cost in spells.items() if cost is not None}
    reactive = {oid for role in ("counter", "stack", "protect") for oid in score["evidence"].get(role, ())}
    guards = set(score["evidence"].get("protect", ()))
    responses = {}
    for i in spells:
        card = cards[i]
        answer = score.get("responses", {}).get(card["oracleId"])
        if answer:
            if answer["ready"] and answer["cost"] is not None:
                responses[i] = ceil(answer["cost"])
        elif (i in fixed and card["oracleId"] in reactive
              and ("Instant" in card["type_line"].split(" // ")[0].split()
                   or "Flash" in (card.get("keywords") or ()))
              and len(card.get("faces_json") or []) <= 1):
            responses[i] = spells[i]
    sections = []
    chapters = {}
    for leader in leaders:
        cost = _cost(leader)
        if cost is None:
            continue
        rows = []
        defenses = {i: method for i in spells if cards[i]["oracleId"] in guards
                    and (method := protection.route(cards[i], leader))}
        direct = {i: method["fee"] for i, method in defenses.items() if method["mode"] == "hand"}
        reserve = dict(responses)
        for i, price in direct.items():
            reserve[i] = min(price, reserve.get(i, price))

        def row(kind, indices=(), *, group="", prior=False, need=0, fees=None, prices=None):
            quantities = Counter()
            if prices is None:
                prices = spells
            if fees:
                prices = {i: spells[i] + fees[i] for i in indices}
            for i in indices:
                quantities[prices[i]] += cards[i]["quantity"]
            costs = tuple(sorted(quantities.items()))
            values = [_mana(size, lands, t, cost, costs, need, prior) for t in TURNS]
            rows.append(dict(kind=kind, group=group, indices=sorted(indices, key=lambda i: (prices[i], cards[i]["card_name"])),
                             count=sum(quantities.values()), chances=values))
            if fees:
                rows[-1]["fees"] = {cards[i]["oracleId"]: fees[i] for i in indices}

        row("cast")
        line = leader["type_line"].split(" // ")[0].split()
        text = ((leader.get("faces_json") or [leader])[0].get("oracle_text") or leader.get("text") or "").lower()
        if "Creature" in line and "Defender" not in (leader.get("keywords") or ()):
            haste = bool(re.search(r"(?:^|\n|, )haste(?:$|\n|,| \()", text))
            row("attack", prior=not haste)
        if reserve:
            row("reserve", reserve, need=1, prices=reserve)
            if direct == reserve:
                rows[-1]["guardOnly"] = True
                rows[-1]["defense"] = {str(i): defenses[i] for i in direct}
            elif direct:
                row("saveNow", direct, need=1, prices=direct)
                rows[-1]["defense"] = {str(i): defenses[i] for i in direct}
        # The permanent must be drawn and deployed before this turn. Only
        # its activation or equip cost competes with the commander this turn.
        for mode, kind in (("activate", "saveReady"), ("equip", "equip")):
            prices = {i: m["fee"] for i, m in defenses.items() if m["mode"] == mode}
            if not prices:
                continue
            methods = tuple(sorted((defenses[i]["setup"], fee, cards[i]["quantity"])
                                   for i, fee in prices.items()))
            rows.append(dict(kind=kind, group="", count=sum(q for _, _, q in methods),
                             indices=sorted(prices, key=lambda i: (prices[i], cards[i]["card_name"])),
                             defense={str(i): defenses[i] for i in prices},
                             chances=[protection.deployed(size, lands, t, cost, methods) for t in TURNS]))
        if "your second spell" in text and len(fixed) >= 2:
            row("double", fixed, prior=True, need=2)
        # A partner's matches must not count toward the first leader's plan.
        _, reasons = support(cards, [leader], lands, set())
        groups = defaultdict(set)
        for i in fixed:
            for reason in reasons.get(i, ()):
                groups[reason].add(i)
        fuel, targets = [], []
        for i, match in conditional(cards, [leader]).items():
            if i not in fixed:
                continue
            if match.exchange:
                (targets if match.target else fuel).append(i)
            else:
                groups[match.reason].add(i)
        if fuel and targets:
            # Commander mana and both pieces on the prior turn leave a turn
            # between discarding the target and sacrificing the cheaper card.
            a, b = (sum(cards[i]["quantity"] for i in ids) for ids in (fuel, targets))
            values = [exchange_ready(size, lands, cost, a, b, t-1) for t in TURNS]
            rows.append(dict(kind="exchange", group="Artifact sacrifice and discard target",
                             indices=sorted(fuel)+sorted(targets), targets=sorted(targets),
                             count=a+b, chances=values))
        used = set()
        if saga_timing.rewinds(text) and "Creature" in line and "Defender" not in (leader.get("keywords") or ()):
            chapters = {i: part for i in sorted(fixed) if (part := saga_timing.chapter(cards[i]))}
            if chapters:
                # Cast the Saga before combat with the commander already out.
                # Rewinding it does not itself trigger the chapter. That needs
                # the next lore counter, ordinarily in the next first main phase.
                row("rewind", chapters, group="Saga before combat", prior=True, need=1)
                def repeat(indices, kind, title):
                    row(kind, indices, group=title, prior=True, need=1)
                    rows[-1]["chances"] = [0., *rows[-1]["chances"][:-1]]
                repeat(chapters, "repeat", "First chapter after an attack")
                removal_chapters = [i for i,c in chapters.items() if c["removal"]]
                if removal_chapters:
                    repeat(removal_chapters, "repeatRemoval", "Targeted exile or destruction on chapter I")
                groups.pop("Saga chapters", None)
                used.add(frozenset(chapters))
        # Price one draw with a matching commander separately from the
        # spell itself. Do not assume later activations or combat succeeded.
        fees = {}
        for i in groups.pop(draw_pressure.GROUP, ()):
            payoff = score.get("payoffEffects", {}).get(cards[i]["oracleId"])
            if payoff:
                for route in payoff["sources"]:
                    if route["oracleId"] == leader["oracleId"]:
                        fees[i] = route["cost"] + payoff["payment"]
        if fees:
            row("drawPayoff", fees, group=draw_pressure.GROUP, prior=True, need=1)
            if any(fees.values()):
                row("drawPayment", fees, group="Payoff and one draw", prior=True, need=1, fees=fees)
            used.add(frozenset(fees))
        attacks = {i:route for i in groups.pop(REPEAT_ATTACK,()) if (route:=finish_windows.combat_cost(cards[i]))}
        if attacks:
            options = tuple(sorted((*route,cards[i]["quantity"]) for i,route in attacks.items()))
            rows.append(dict(kind="repeatAttack",group=REPEAT_ATTACK,
                             indices=sorted(attacks,key=lambda i:(attacks[i],cards[i]["card_name"])),
                             count=sum(v[-1] for v in options),
                             chances=[finish_windows.extra_attack(size,lands,cost,options,t) for t in TURNS]))
            used.add(frozenset(attacks))
        for reason, indices in sorted(groups.items(), key=lambda x: (-len(x[1]), x[0])):
            if frozenset(indices) in used:
                continue
            row("support", indices, group=reason, prior=True, need=1)
            used.add(frozenset(indices))
            if len(used) >= 2:
                break
        sections.append(dict(name=leader["card_name"], cost=cost, rows=rows))
    combos = _combos(snapshot, library, leaders)
    if not sections and not combos:
        return None
    result = dict(turns=TURNS, lands=lands, size=size, sections=sections, combos=combos)
    conditions = mana_base.opponent_table(cards,score.get("manaBase"))
    if conditions:
        result["opponentMana"] = conditions
    if score.get("damageRoutes"):
        indices = {c["oracleId"]:i for i,c in reversed(list(enumerate(cards)))}
        result["damageRoutes"] = [dict(index=indices[oid],**row) for oid,row in score["damageRoutes"].items()
                                  if row.get("chances") and oid in indices]
    if score.get("removalActions"):
        result["removalActions"] = removal.estimates(cards,score["removalActions"],size,lands,TURNS)
    if score.get("finishWindows"):
        result["finishWindows"] = finish_windows.estimates(cards, score["finishWindows"], size, lands, TURNS)
    if chapters:
        result.update(chapters={str(i):c["text"] for i,c in chapters.items()},
                      sagaEngines=saga_timing.alternatives(cards, spells, chapters, TURNS, size, lands))
    return result
