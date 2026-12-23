"""Offline Commander scorer using card evidence, fixed calibration and deck restrictions.

See scoring_profile.py for calibration terms. Scores never read deck names, provider
results or user overrides. Missing catalog evidence leaves the other reports intact.
"""
from datetime import datetime, timezone
from math import ceil, comb
import re


from . import competitive, draw_pressure, resource_roles, score_faces, finish_windows, spell_modes, win_requirements
from . import scoring_profile as profile, finish_pace, empty_pressure
from .mana_support import can_help, funded_hands, source

VERSION = 53
EVIDENCE = ("ramp", "early", "reducer", "fast", "draw", "engine", "tutor", "top", "counter",
            "stack", "otherStack", "spot", "optional", "tax", "hate", "wipe", "protect", "recur", "life", "replay",
            "army", "spell", "burn", "team", "beater", "alternate", "turns", "magecraft", "payoff",
            "fetch", "casting", "burst", "dig", "fix", "modes", "broadCounter", "abilityCounter", "alternative", "conditional", "sagaEngine")
WEIGHTS = {"speed": 34, "consistency": 28, "interaction": 19, "winCondition": 19}


def chance(size, hits, draws):
    """At least one hit in draws from the library, without replacement."""
    return 1 - comb(size - hits, draws) / comb(size, draws)


def land_drops(size, lands, draws, minimum):
    return 1 - sum(comb(lands, k) * comb(size - lands, draws - k)
                   for k in range(minimum)) / comb(size, draws)


def _role(card, role):
    return (card.get("roleTags") or {}).get(role, ())


def _ramp(card):
    if not _role(card, "Ramp") or source(card).reason in ("Stored mana", "Filter", "Generic recursion"):
        return False
    text = card.get("text", "")
    # A land for the opponent, a fetch to hand and mana fixing aren't acceleration.
    if _role(card, "Interaction") and re.search(r"(?:its |that permanent.s )controller may search", text, re.I):
        return False
    if "search your library" in text.lower() and "onto the battlefield" not in text.lower():
        return bool(re.search(r"\badd \{|cost .* less to cast", text, re.I))
    return True


def _token_source(text):
    return (re.search(r"\bcreates? [^.\n]*\btoken", text) and "opponent creates" not in text
            and re.search(r"whenever|at the beginning|: create|creature tokens|\bpopulate\b", text))


def _charge_support(card, text, line):
    return ("proliferate" in text or ("double the number of" in text and "counter" in text)
            or ("artifact" in line and "charge counter" in text and not _ramp(card)))


def _shared_engine(cards, baseline):
    """Find repeatable engines with the same resource in the full 100.

    A resource package can offset sparse rank coverage without counting a card
    in the library as an available commander. Do not add unrelated packages.
    """
    engines = {"tokens": set(), "charge counters": set()}
    support = {"tokens": 0, "charge counters": 0}
    for c in cards:
        line = c["type_line"].lower().split(" // ")[0]
        if "land" in line.split() or c.get("mana_value") is None:
            continue
        text = (c.get("text") or "").lower().split(" // ")[0]
        permanent = any(k in line for k in ("creature", "artifact", "enchantment", "planeswalker"))
        if permanent and re.search(
                r"tokens would be created under your control, (?:those tokens plus|twice that many)|"
                r"whenever (?:a token you control enters|one or more tokens you control enter), "
                r"(?:you may )?(?:put a \+1/\+1 counter on each creature|draw|tap target|create)", text):
            engines["tokens"].add(c["oracleId"])
        elif _token_source(text) or re.search(r"(?:^|[,:.] |you may )investigate\b", text):
            support["tokens"] += c["quantity"]
        if permanent and re.search(
                r"\bput [^.\n]*charge counters? on (?:up to one (?:other )?)?target artifact", text):
            engines["charge counters"].add(c["oracleId"])
        elif _charge_support(c, text, line):
            support["charge counters"] += c["quantity"]
    # A single permanent closes half of the gap. Redundancy closes the rest.
    depth, evidence = baseline, None
    for key, ids in engines.items():
        target = min(12, support[key])
        value = baseline + min(1, len(ids) / 2) * (target - baseline)
        if value > depth:
            depth = value
            evidence = dict(resource=key, slots=support[key], engines=sorted(ids))
    return depth, evidence


def _closing_cost(card, commander, leader_cost):
    plan = _closing_plan(card, commander, leader_cost)
    if plan is not None:
        return plan[0]
    effect = draw_pressure.payoff(card)
    if effect:
        if effect.independent:
            return ceil(card["mana_value"])
        if any(d.side == effect.side for d in draw_pressure.drivers(commander.lower())):
            return max(leader_cost, ceil(card["mana_value"]))
    return None


def _closing_plan(card, commander, leader_cost, *, printed_win=True):
    """Recognize pressure across combat, drain, alternate wins and commander damage."""
    text = card.get("text", "").lower()
    line = card.get("type_line", "").lower()
    mv = card.get("mana_value")
    if not printed_win:
        text = text.replace("you win the game", "")
    payment = spell_modes.minimum(card)
    if mv is None or payment is None:
        return None
    # A supporting trigger needs its commander. Two spells can be cast on separate turns.
    support = (max(leader_cost, ceil(payment)), True)
    if "target" in text and "each other creature" in commander and "copy that spell" in commander and re.search(
            r"target creature [^.]*?(?:gets? \+|gains? (?:double strike|trample))", text):
        return support
    if "cast or copy" in text and ("instant or sorcery" in commander or "second spell" in commander):
        return support
    if "remove a lore counter from each" in commander and "saga" in line:
        return support
    if "equipped" in commander and "equipment" in line and re.search(r"gets? \+", text):
        return support
    if "whenever you cast a creature spell" in commander and "creature" in line.split():
        limit = re.search(r"if that spell's power is (\d+) or greater, [^.\n]*deals damage [^.\n]*to each opponent", commander)
        power = str(card.get("power") or "")
        if limit and power.isdecimal() and int(power)>=int(limit[1]):
            return support
    # A qualifying spell can fuel the next trigger with cards, copies or recursion.
    burn = re.search(r"whenever you cast a noncreature spell with mana value (\d+) or greater,"
                     r"[^.]*damage to each opponent", commander)
    if (burn and "creature" not in line and mv >= int(burn[1])
            and (_role(card, "Card draw") or _role(card, "Recursion") or "copy target" in text)):
        return support
    # Token engines that turn the same resource into extra bodies or a team-wide attack.
    if (("tokens would be created" in commander and "those tokens plus" in commander)
            or ("token you control enters" in commander and "on each creature you control" in commander)):
        if _token_source(text):
            return support
    if "creature" in line and resource_roles.replicates(text):
        return ceil(payment), False
    if resource_roles.charge_driver(commander) and resource_roles.charge_pressure(text, line):
        return support
    if resource_roles.land_pressure(text, commander):
        return support
    if resource_roles.artifact_army(commander) and resource_roles.artifact_pressure(text):
        return support
    # An extra combat on another player's turn can be defensive or goad
    # support. It is not an extra attack with this deck's own creatures.
    if finish_windows.opponent_combat(text):
        text = text.replace("additional combat phase","")
    # A small amount of incidental damage is not a standalone game-ending line.
    if re.search(r"whenever (?:an? |one or more )?creatures? you control attacks?[^.\n]*"
                 r"(?:gets? \+[^.\n]* for each|gains? double strike)|"
                 r"(?:creatures|artifacts) you control [^.\n]*become [^.\n]*creatures|"
                 r"creatures you control [^.\n]*gain [^.\n]*double strike", text):
        return ceil(payment), False
    if ("opponents you attacked" in commander and
            resource_roles.attack_pressure(text)):
        return support
    if re.search(r"you win the game|each opponent loses (?:x|life equal|half)|each opponent sacrifices half|"
                 r"(?:that much|x|[4-9]|\d\d+) damage to each opponent|double (?:the )?(?:power|damage)|"
                 r"additional combat phase|take (?:an?|two) extra turns?|"
                 r"creatures you control (?:have|gain|get) (?:double strike|trample|\+[2-9x])", text):
        return ceil(payment), False
    power = str(card.get("power") or "")
    if power.isdigit() and int(power) >= 5 and set(card.get("keywords") or ()) & {
            "Flying", "Trample", "Double strike", "Menace", "Haste"}:
        return ceil(mv), False
    if resource_roles.graveyard_tokens(commander) and resource_roles.moves_from_graveyard(text):
        return max(leader_cost, ceil(resource_roles.exit_payment(text,payment))), True
    return None


def _payoffs(spells, leaders, *, unmet=()):
    """Return one access route per physical slot and evidence keyed by Oracle ID."""
    def cost(leader):
        mv = leader.get("mana_value")
        return mv if mv is not None and "{X}" not in (leader.get("mana_cost") or "") else 99

    commander = " ".join(c["text"] for c in leaders).lower()
    least = min(map(cost, leaders))
    cheapest = tuple(c for c in leaders if cost(c) == least)
    routes, effects = [], {}
    for card in spells:
        plan = _closing_plan(card, commander, least, printed_win=card.get("oracleId") not in unmet)
        detail = draw_pressure.evidence(card, leaders)
        if detail:
            effects[card["oracleId"]] = detail
            # Independent life loss works even without a commander in play.
            if detail["independent"]:
                routes.append((card, ceil(card["mana_value"]), ()))
                continue
            if plan is None:
                eligible = {s["oracleId"] for s in detail["sources"]}
                sources = tuple(c for c in leaders if c["oracleId"] in eligible)
                price = min(map(cost, sources))
                routes.append((card, max(price, ceil(card["mana_value"])),
                               tuple(c for c in sources if cost(c) == price)))
                continue
        if plan is not None:
            routes.append((card, plan[0], cheapest if plan[1] else ()))
    return routes, effects


def _affordable(size, lands, costs, turn):
    """Exact joint draw of lands and one qualifying effect within a land-only budget."""
    draws = 7 + turn
    nonlands = size - lands
    hits = 0
    for n in range(min(lands, draws) + 1):
        usable = sum(mv <= min(n, turn) for mv in costs)
        hits += comb(lands, n) * (comb(nonlands, draws-n) - comb(nonlands-usable, draws-n))
    return hits / comb(size, draws)


def _pressure_access(size, lands, finishers, accelerators, turn=7, *, restricted=()):
    """Estimate access on natural draws, allowing one cheap source of additional mana.

    Given n lands, count hands with a payoff costing at most n. Among the
    remaining hands count those with both a ramp card and a payoff costing
    n+1. Only separate cards may fill those two roles. This estimates access
    to cards and mana, without assuming an unobstructed win.
    """
    draws = 7 + turn
    spells = size - lands
    hits = 0
    for n in range(min(lands, draws) + 1):
        budget = min(n, turn)
        left = spells - sum(mv <= budget for mv in finishers)
        slots = draws - n
        ways = comb(spells, slots) - comb(left, slots)
        reachable = sum(1 << i for i, mv in enumerate(finishers) if mv == budget + 1)
        if reachable:
            limit = min(budget, turn-1)
            ramp = sum(mv <= limit for mv in accelerators)
            ways += funded_hands(left, slots, reachable, ramp, [m for mv,m in restricted if mv <= limit])
        hits += comb(lands, n) * ways
    return hits / comb(size, draws)


def _top_cast(size, lands, spells, acceleration, leaders, turn=7, *, restricted=()):
    """Expected access to a free spell off an attack, with summoning sickness.

    Take one look per turn the commander is available. Use the marginal chance
    of reaching its cost by the preceding turn and of first hitting on that
    look. This does not assume top-deck manipulation or an attack on entry.
    """
    best = 0
    for leader in leaders:
        text = leader["text"].lower()
        match = re.search(r"mana value is (odd|even)\b", text)
        if not (match and "attacks" in text and "top card of your library" in text
                and "without paying its mana cost" in text and leader.get("mana_value")):
            continue
        hits = sum(c.get("mana_value") is not None and c["mana_value"] % 2 == (match[1] == "odd")
                   and "{X}" not in c.get("mana_cost", "") for c in spells)
        need = ceil(leader["mana_value"])
        total = 0
        for look in range(1, turn):
            deadline = turn - look
            if deadline + 1 < need:
                break
            draws = deadline + 7
            ready = land_drops(size, lands, draws, need) if deadline >= need else 0
            # At most one separate cheap accelerator is credited.
            n = need - 1
            # When casting one turn ahead of curve the hand can contain
            # extra lands even though only 'deadline' have been played.
            maximum = min(draws, lands) if n == deadline else min(n, lands)
            ramp = sum(mv <= min(n, deadline-1) for mv in acceleration)
            ramp += sum(p.ability.budget <= min(n, deadline-1) and p.accepts(leader) for p in restricted)
            for count in range(n, maximum + 1):
                ready += comb(lands, count) * (comb(size-lands, draws-count) -
                         comb(size-lands-ramp, draws-count)) / comb(size, draws)
            total += ready * (chance(size, hits, look) - chance(size, hits, look-1))
        best = max(best, total)
    return best


def _combos(snapshot):
    matches = snapshot["combos"]
    names = {c["oracleId"]: c["card_name"] for c in snapshot["cards"]}
    # Only the included bucket satisfies quantity, identity, zone and commander.
    # The pair summaries cover the full catalog, even when detail rows are capped.
    pairs = [tuple(line["ids"]) for field in ("pairs", "setupPairs") for line in matches.get(field, ())]
    groups = list(pairs)
    for line in matches.get("included", ()):
        if line.get("pairType") or line.get("wrongZone") or line.get("requires") or line.get("setupRequirement"):
            continue
        if any(re.search(r"\bopponents?\b", p, re.I) for p in line.get("prerequisites", ())):
            continue
        if any(re.search(r"infinite (?:damage|combat|turns|creature tokens|life loss)|win the game",
                         v, re.I) for v in line.get("results", ())):
            groups.append(tuple(p["oracleId"] for p in line["pieces"]))
    # Count only disjoint lines for redundancy. A shared bottleneck cannot earn two bonuses.
    used, independent = set(), 0
    for group in sorted(groups, key=lambda g: (len(g), sorted(g))):
        if not used.intersection(group):
            used.update(group)
            independent += 1
    return [" + ".join(names[oid] for oid in pair) for pair in pairs], independent


def _bracket(snapshot, power, pairs, pace=None):
    guide = snapshot["guidance"]
    # A high total can reflect late value or defense alone. For promotion
    # on power, also require a fast setup. Rule-based floors are independent.
    tier = 3 if power >= 6.6 else 2
    reasons = []
    if guide["listed"]:
        cards = ", ".join(snapshot["cards"][i]["card_name"] for i in guide["listed"])
        reasons.append("Game Changers · " + cards)
    current = guide["current"]
    excluded = max(current["over"], default=0)
    tier = max(tier, 1 + excluded)
    if excluded:
        # Fast mana is already included in the Game Changer total. Explain
        # each binding limit separately without adding their counts.
        limits = []
        for category,key,label in (("limits","total","Game Changers"),("fast","fastCount","Permanent Fast Mana")):
            caps = current.get(category) or ()
            total = current.get(key)
            if excluded<=len(caps) and caps[excluded-1] is not None and total is not None and total>caps[excluded-1]:
                limits.append(f"{total} {label} (limit {caps[excluded-1]})")
        if limits:
            reasons.insert(0, f"Exceeds Bracket {excluded} limits for " + " and ".join(limits) + ".")
    if pairs:
        # A deck-as-built recommendation, independent of a pilot's intent.
        tier = max(tier, 4)
        reasons.extend("Two-card combo · " + pair for pair in pairs[:5])
    turns = set()
    for event in snapshot.get("patterns", ()):
        name = snapshot["cards"][event["index"]]["card_name"]
        if event["kind"] == "land":
            tier = 5
            reasons.append("Mass land denial · " + name)
        elif event["kind"] == "turn":
            turns.add(name)
            if re.search(r"\b(?:two|three|four|five|x|that many) extra turns", event["rule"], re.I):
                tier = max(tier, 4)
                reasons.append("Multiple extra turns · " + name)
    if len(turns) > 1:
        tier = max(tier, 4)
        reasons.append("Extra turns · " + ", ".join(sorted(turns)))
    for line in snapshot["combos"].get("included", ()):
        if line.get("pairType") == "opponent":
            continue
        if any("infinite extra turn" in r.lower() for r in line["results"]):
            tier = max(tier, 4)
            reasons.append("Extra-turn loop · " + " + ".join(p["name"] for p in line["pieces"]))
            break
    if tier < 4 and power >= 7.9:
        if pace:
            tier = 4 if pace["supported"] else 3
            reasons.append(f"Power {power:.2f} · Turn-five setup {pace['chance']:.1%} "
                           f"against a {pace['reference']:.1%} high-power reference.")
        else:
            reasons.append(f"Power {power:.2f}. Early setup could not be verified.")
    if not reasons:
        reasons.append("Power " + format(power, ".2f") + " sets this bracket. No higher restriction was detected.")
    return tier, reasons


def rank_context(cards, n, use_rank):
    """Downweight projections when staple depth is below the calibration range.

    Use the lower quartile of the development set (12), and give a dense theme
    an alternative to generic staples. Missing ranks are never counted as weak.
    This is an estimated adjustment, not an observed win rate or EDHREC Lift.
    """
    library = [c for c in cards if c["role"] == "main"]
    size = sum(c["quantity"] for c in library)
    nonlands = [c for c in library if "Land" not in c["type_line"].split(" // ")[0]]
    slots = sum(c["quantity"] for c in nonlands)
    known = [c for c in nonlands if profile.rank_points(c.get("edhrec_rank")) is not None]
    quality = [profile.rank_points(c["edhrec_rank"]) for c in known for _ in range(c["quantity"])]
    staples = sum(v >= 3 for v in quality)
    density = max(staples, min(n["payoff"], int(n["synergy"])))
    factor = 1.
    resource = None
    if use_rank and quality and density < 12:
        density, resource = _shared_engine(cards, density)
        # Shrink the adjustment toward neutral in proportion to the missing
        # share. Project staple frequency from known cards only, interpolating
        # adjacent integer counts so a single unknown never removes the factor.
        share = len(quality) / slots
        estimated = min(12, max(density, staples / share))
        lo = int(estimated)
        access = chance(size, lo, 10)
        if lo < 12:
            access += (estimated - lo) * (chance(size, lo + 1, 10) - access)
        factor = 1 - share * (1 - max(.75, access / chance(size, 12, 10)))
    return dict(staples=staples, supported=density, factor=round(factor, 6), shared=resource,
                mean=round(sum(quality)/len(quality), 3) if quality else None)


def _game_changer_bonus(count):
    """Small density modifier, independent of card roles and bracket floors.

    Standardize on ten slots out of the complete hundred, including the
    command zone. This is a diminishing scale, not a simulation of drawing a
    commander. The first slot earns 0.05. A fast-mana slot counts once.
    """
    return .5 * chance(100, min(100, max(0,count)), 10)


def _power(weighted, bonus=0.):
    """Continue the linear fit smoothly from 9 to the maximum possible input.

    At 9 the slope is still one. The remaining interval shrinks to one
    point and the slope approaches zero only as the weighted axes reach 10.
    """
    raw = 1.13425 * weighted - .39538
    if raw > 9:
        span = 1.13425 * 10 - .39538 - 9
        raw = 10 - max(0., 1 - (raw-9)/span) ** span
    # Above nine, spend the same fraction of the remaining headroom.
    # This avoids collapsing tuned lists at ten. Round only at the end.
    raw = max(0.,raw)
    return round(raw + min(1.,10-raw)*bonus, 2)


def evaluate(snapshot, *, use_rank=True):
    """Return the standard five-axis score payload, or no score for incomplete evidence."""
    if (not snapshot or not snapshot.get("isCommander") or not snapshot.get("tagsUpdated")
            or not snapshot.get("combos") or not snapshot.get("guidance") or snapshot.get("construction")):
        return None
    cards = snapshot["cards"]
    if any(not c.get("oracleId") for c in cards):
        return None
    cards, gated = score_faces.project(cards)
    leaders = [c for c in cards if c["role"] in ("commander", "partner")]
    library = [c for c in cards if c["role"] == "main" for _ in range(c["quantity"])]
    size = len(library)
    if len(leaders) not in (1, 2) or size + len(leaders) != 100 or not snapshot['combos'].get('identified'):
        return None
    spells = [c for c in library if "Land" not in c["type_line"].split(" // ")[0]]
    lands = size - len(spells)
    def cost(c):
        minimum = spell_modes.minimum(c)
        return minimum if minimum is not None and "{X}" not in c.get("mana_cost", "") else 99
    ramp = [c for c in spells if _ramp(c)]
    requirements = win_requirements.assess(cards, snapshot["combos"])
    # A delayed finish is measured on its own timeline. It cannot also
    # count as a standalone payoff the moment the card is cast.
    timed = {key:rule["coverage"] for key,rule in requirements.items() if "coverage" in rule}
    try:
        empty = empty_pressure.measure(cards, requirements)
    except (KeyError, TypeError, ValueError, IndexError, AttributeError, ArithmeticError):
        empty = {}  # Optional timing cannot block incomplete previews.
    # Holding a payoff alone does not empty a library. Use the paid
    # fraction for this slot and keep separate uses like card draw intact.
    timed.update({k:v["coverage"] for k,v in empty.items()})
    unmet = {key for key, rule in requirements.items() if not rule["supported"] or key in timed}
    closing, effects = _payoffs(spells, leaders, unmet=unmet)
    closing_ids = {id(c) for c, price, sources in closing}
    assisted = {id(c): price for c, price, sources in closing
                if sources and _closing_plan(c, "", 0, printed_win=c["oracleId"] not in unmet) is None}
    pairs, distinct = _combos(snapshot)

    # Joint probability of two land drops and at least one cheap spell in nine natural cards.
    opening = _affordable(size, lands, [2 for c in spells if cost(c) <= 2], 2)
    report = {}
    mana_session = {}
    n, groups = profile.collect(cards, leaders, {id(c) for c in ramp},
                                closing_ids,
                                pairs, distinct, use_rank=use_rank, report=report, assisted=assisted, unmet=unmet, timed=timed,
                                mana_session=mana_session)
    windows = {cards[i]["oracleId"]: item for i, item in report["windows"].items()}
    for c in cards:
        key = c["oracleId"]
        if key in empty and key not in windows and (gate := finish_windows.window(c)):
            windows[key] = dict(gate, early=False)
    # The access estimate measures the card and its casting cost. For X
    # spells require enough to produce the stated effect, never just X=0.
    finishers = [max(price, windows.get(c["oracleId"], {}).get("price", 0))
                 for c,price,_ in closing]
    axes = profile.strength(n, groups)
    context = rank_context(cards, n, use_rank)
    for key in ("speed", "consistency", "resilience"):
        axes[key] = round(axes[key] * context["factor"], 2)
    listed = set(snapshot["guidance"]["listed"])
    changers = sum(c["quantity"] for i,c in enumerate(cards) if i in listed)
    bonus = _game_changer_bonus(changers)
    def combine():
        weighted = round(sum(axes[key] * weight for key, weight in WEIGHTS.items()) / 100, 5)
        return weighted, _power(weighted, bonus)
    acceleration, restricted, limits = [], [], []
    for i, pay in report["payments"].items():
        card = cards[i]
        budget = pay.ability.budget
        if (budget is None or budget > 3 or card["role"] != "main" or id(card) in closing_ids):
            continue
        if pay.targets is None and pay.ability.reusable:
            acceleration.extend([budget] * card["quantity"])
            continue
        # Only this producer's legal payoffs can use its mana. When both
        # costs apply, require the same source to work on each relevant turn.
        mask = 0
        for j, (target, _, sources) in enumerate(closing):
            required = max(ceil(target["mana_value"]),windows.get(target["oracleId"],{}).get("price",0))
            if any(can_help(pay, leader, target, cost(leader) if leader else -1, required)
                   for leader in sources or (None,)):
                mask |= 1 << j
        restricted.extend([pay] * card["quantity"])
        limits.extend([(budget,mask)] * card["quantity"])
    free = _top_cast(size, lands, spells, acceleration, leaders, restricted=restricted)
    access = _pressure_access(size, lands, finishers, acceleration, restricted=limits)
    access += (1 - access) * free

    def count(tag):
        return len(groups[tag])

    mana = {}
    general = 0
    for i, pay in report["payments"].items():
        budget = pay.ability.budget
        card = cards[i]
        if budget is not None and budget <= 2 and pay.targets is None and card["role"] == "main":
            general += card["quantity"]
        mana[card["oracleId"]] = dict(reason=pay.ability.reason, budget=budget,
            limited=pay.targets is not None, leaders=list(pay.leaders), matches=pay.library,
            targets=sorted(pay.targets or ()),
            coverage=round(pay.coverage, 5), weight=round(report["ramp_weights"][i], 6))
    details = dict(
        speed=f"{count('ramp')} ramp cards. {general} can provide general mana with two lands or fewer. "
              f"Average cast cost {n['curve']:.2f}. {opening:.0%} chance of two lands and a cheap spell by turn two.",
        consistency=f"{count('draw')} draw cards, {count('engine')} draw engines and {count('tutor')} nonland tutors. "
                    f"{count('fix')} lands provide fixing or search.",
        interaction=f"Answers {count('answer')} · Counterspells {count('counter')} · Spells returned to hand "
                    f"{count('stack')} · Other stack responses {count('otherStack')} · Board wipes {count('wipe')}.",
        resilience=f"{count('recovery')} distinct slots cover protection, recursion, counterspells, "
                   "other disruption or life gain. The resilience rating has no separate weight in power. "
                   "Affordable commander saves contribute through interaction.",
        winCondition=f"{count('threat')} cards apply pressure or provide payoffs. "
                     f"Independent combos {distinct}. "
                     + (f"Chance of reaching a recognized payoff from the library by turn seven is {access:.0%}."
                        if finishers or free else "No standalone payoff from the library was measured. Team setups are evaluated separately."))
    if any(rule.get("chain") for rule in requirements.values()):
        details["winCondition"] += " This draw estimate excludes finishes that need a Treasure loop and a later upkeep."
    land_checks = (report["manaBase"] or {}).get("landTriggers") or {}
    for card in cards:
        trial = land_checks.get(card["oracleId"])
        if trial:
            details["winCondition"] += (f' {card["card_name"]} needs {trial["needed"]} different land names. '
                                        f'Played first, it made tokens by turn nine in {trial["byNine"]:.1%} '
                                        f'of test hands. Tokens could attack in {trial["coverage"]:.1%} of turns '
                                        '7 through 10 if they survived. This share sets the token weight.')
    if any(resource_roles.charge_driver(c["text"].lower()) for c in leaders):
        details["winCondition"] += " Adding counters alone supports the engine. Attackers, damage and alternate wins count as pressure."
    if any(resource_roles.land_outlet(c["text"].lower()) for c in leaders):
        details["winCondition"] += " Land sacrifice can fuel growth, creature tokens or damage. Replaying lands supports the engine."
    if any(resource_roles.imports_creature(c["text"].lower()) for c in leaders):
        details["winCondition"] += " Assimilating a creature from an opponent's library adds an artifact creature without paying its cost. Its size varies."
    for leader in leaders:
        levels = resource_roles.station_levels(leader.get("text") or "")
        if levels:
            thresholds = " and ".join(map(str, levels))
            details["winCondition"] += (f" {leader['card_name']} needs {thresholds} charge counters"
                                        " to unlock its station abilities. Mana access alone does not unlock them.")
    if report["topPlan"] and (report.get("commanderTrigger") or {}).get("kind")!="reveal":
        plan = report["topPlan"]
        details["consistency"] += (f" With {plan['landDrops']} random lands, expect {plan['expectedNames']:.1f} different names."
                                   f" The next card has a {plan['spell']:.0%} chance to meet the free cast limit"
                                   f" and a {plan['land']:.0%} chance to be a land. Targets and extra costs still apply.")
        if plan["repeat"]:
            details["consistency"] += (f" Estimated mana to cast by turn six for a possible second trigger"
                                       f" on attack by turn seven is {plan['repeat']:.0%}.")
    defense = report.get("commanderDefense")
    if defense:
        details["interaction"] += (f" Dedicated protection cards tested with the commander · {len(defense['cards'])}."
                                   f" Their coverage equals {defense['units']:.2f} answer slots after drawing and paying for them."
                                   " Cards already counted as answers receive no second credit.")
    if n.get("cheapAccess"):
        details["interaction"] += (f" {count('cheapAnswer')} cheap answers. Beyond five library slots, credit "
                                   "depends on the chance of seeing one in the first ten cards.")
    if report["removals"]:
        details["interaction"] += (f" Spot interaction {count('spot')} · Activated abilities "
                                   f"{sum(cards[i]['quantity'] for i,r in report['removals'].items() if r.kind in ('land','activation'))}.")
    if any(row["units"] for row in report["damage"].values()):
        details["winCondition"] += " Extra damage setups are weighted by access to a compatible second card and sufficient mana."
    for card in cards:
        oid = card["oracleId"]
        if oid in unmet:
            condition = requirements[oid]
            kind = condition["kind"]
            if oid in empty:
                sample = empty[oid]
                details["winCondition"] += (f' With {card["card_name"]} in the opening seven, '
                    f'{sample["windows"][1]["share"]:.1%} of starts could meet its empty-library condition by '
                    f'turn seven. The average over turns seven through ten contributes '
                    f'{sample["coverage"]:.2f} of one alternate-win slot. Other card roles count separately.')
                continue
            if kind=="gates" and condition.get("typeSources"):
                details["winCondition"] += (f' {card["card_name"]} has {len(condition["sources"])} distinct Gates. '
                                            f'It needs {condition["needed"]-len(condition["sources"])} more names '
                                            'from temporary land types. This conditional route adds no automatic win points.')
                continue
            if kind=="dice":
                dice=condition["printed"]
                rate=condition["probability"]
                subtype=condition["subtype"]+("s" if dice!=1 else "")
                odds=(f"With all {dice} {subtype} in play, the chance per ordinary roll is {rate:.6%}." if rate else
                      f"The list has {dice} {subtype}, too few dice for that result.")
                details["winCondition"] += (f' {card["card_name"]} needs exactly {condition["needed"]} results of '
                    f'{condition["face"]} in one roll. {odds} Copies and dice modifiers are excluded. '
                    'The roll adds no win points. Other abilities count separately.')
                continue
            if kind in ("growth","hand","attack"):
                title={"growth":"growth counters at upkeep","hand":"exact hand size at upkeep",
                       "attack":"counters or cards in hand on attack"}[kind]
                details["winCondition"] += f' {card["card_name"]} checks {title}.'
                if "trials" in condition:
                    details["winCondition"] += (f' With the card in the opening hand, {condition["byTen"]:.1%} '
                        f'reached the goal by turn 10. Its share of a win slot is {condition["coverage"]:.1%} '
                        'across turns 7–10.')
                    if kind=="growth" and condition["withSpells"]>condition["byTen"]:
                        details["winCondition"] += (f' With three opposing spells per round, two noncreatures, '
                            f'{condition["withSpells"]:.1%} reached it. That scenario adds no points.')
                else:
                    details["winCondition"] += " No verified timing estimate is available."
                continue
            if kind in ("sameName","artifactTotal"):
                suffix=" with one name" if kind=="sameName" else ""
                details["winCondition"] += f' {card["card_name"]} needs {condition["needed"]} artifacts{suffix} at upkeep.'
                if "trials" in condition:
                    details["winCondition"] += (f' Holding it in the opening hand, {condition["byTen"]:.1%} of trials '
                        f'reached the threshold by turn 10 using lands for mana and up to two casts a turn. '
                        f'Turns 7–10 average {condition["coverage"]:.1%} of a win slot.')
                if condition.get("chain"):
                    details["winCondition"] += " A separate Treasure loop can supply the artifacts. Keep the creature and artifacts through the upkeep trigger."
                if condition.get("theft"):
                    details["winCondition"] += " Connecting can steal artifacts. The estimate assumes no opposing artifacts."
                if "trials" not in condition:
                    details["winCondition"] += " A standalone win could not be verified."
                continue
            if kind=="charge":
                details["winCondition"] += f' {card["card_name"]} needs {condition["needed"]} charge counters.'
                if "trials" in condition:
                    details["winCondition"] += (f' On curve with upkeep alone, it wins on turn {condition["alone"]}. '
                        f'With it in the opening hand, {condition["byTen"]:.1%} of trials using lands for mana reach the goal '
                        f'by turn 10. Average across turns 7–10 gives {condition["coverage"]:.1%} of a win slot. '
                        'Trials allow one spell per turn and exclude removal.')
                else:
                    details["winCondition"] += " Setup could not be verified, so this win adds no points."
                continue
            if condition.get("conditional"):
                details["winCondition"] += (f' {card["card_name"]} can follow a self-mill loop if its graveyard '
                                            'requirements are met. The loop earns no separate alternate-win credit.')
                continue
            need = ("a way to empty your library" if kind=="empty" else
                    f'{condition["needed"]} different Gates' if kind=="gates" else
                    f'{condition["needed"]} cards in the library')
            role = " Its card draw still counts." if "Card draw" in (card.get("roleTags") or {}) else ""
            details["winCondition"] += (f' {card["card_name"]} needs {need}. '
                                        f'No matching setup was found, so its alternate win adds no points.{role}')
    if any(v["kind"] in ("growth","hand","attack") for v in requirements.values()):
        details["winCondition"] += " Trials allow two casts a turn, mana from lands and unopposed attacks."
    if windows:
        details["winCondition"] += " Turn estimates separate casting costs from activations and win requirements."
    mana_result = report["manaBase"]
    if mana_result:
        details["consistency"] += (f" Mana base {mana_result['rating']:.2f}/10."
                                   f" {mana_result['paid']:.1%} of tested costs payable on curve.")
        if (quality:=mana_result.get("quality")) and quality.get("bonus"):
            details["consistency"] += f" Land quality adds {quality['bonus']:.2f} to the mana rating."
        if mana_result.get("opening"):
            last = mana_result["opening"]["turns"][-1]
            details["consistency"] += (f" {last['draw']:.1%} of starts see four land slots by turn four."
                                       f" {last['ready']:.1%} keep usable drops through that turn.")
        if mana_result.get("opponentSources"):
            details["consistency"] += " From turn two, mana from opposing land colors counts toward generic costs only."
    if mana_result and (income := mana_result.get("drawWindows")):
        details["consistency"] += (f" Over two rounds, repeatable draw adds {income['extra']:.2f} cards per start "
                                   "after the first draw. See cards for the two table scenarios.")
    if count("sagaEngine"):
        details["winCondition"] += (f" {count('sagaEngine')} other cards can restart chapter I without the commander."
                                    " See Turn estimates for their separate setup.")
    if effects:
        details["winCondition"] += " This estimates draws and casting mana. Triggers and activations still need their setup."
    if count("conditional"):
        details["winCondition"] += (f" Of those, {count('conditional')} can apply pressure with the "
                                    "commander when their setup or combat conditions are met.")
    if report["exchange"]:
        details["winCondition"] += (f" Natural draws give a {report['exchange']:.0%} chance of commander mana, "
                                    "an artifact to sacrifice and a separate discard target by turn six. "
                                    "You still need the artifact in play and the target in the graveyard.")
    if count("lock") and count("counter"):
        caution = " " + cards[groups["lock"][0]]["card_name"] + " can prevent your counterspells from working."
        details["interaction"] += caution
        details["resilience"] += caution
    rebuild = report.get("boardRecovery")
    if rebuild:
        details["resilience"] += (f" After all creatures are destroyed at the end of turn five,"
                                  f" {rebuild['seven']:.1%} of starts can restore a lost creature by turn seven"
                                  " without returning opponents’ creatures.")
        if rebuild["units"] or rebuild["replaced"]:
            details["consistency"] += (f" Recovery after a board wipe contributes {rebuild['units']:.2f} replay slots"
                                       " after removing overlap with other roles.")
    trigger = report.get("commanderTrigger")
    if trigger:
        if trigger["kind"] == "discover":
            details["consistency"] += (f" By turn seven, the commander enters in {trigger['entered']:.1%} of starts. "
                                       f"A later matching creature is cast in {trigger['repeat']:.1%}.")
            details["speed"] += (f" The first two discover triggers save {trigger['saved']:.2f} mana per start. "
                                 "Cards taken in hand add no mana.")
        elif trigger["kind"] == "exilePlay":
            details["consistency"] += (f" Through turn seven, the first two attacks exile {trigger['exiled']:.2f} "
                                       f"eligible cards per start. Only the {trigger['cards']:.2f} played from exile count.")
        elif trigger["kind"] == "evoke":
            details["speed"] += (f" By turn seven, paid evocations produce {trigger['copies']:.2f} temporary copies "
                                 f"per start. The granted cost of {trigger['fee']} saves {trigger['saved']:.2f} mana "
                                 "per start against printed costs, excluding creatures with native evoke or discounts.")
            details["consistency"] += (f" By turn seven, {trigger['doubled']:.1%} of starts repeat an entry effect "
                                       f"and {trigger['recurring']:.1%} repeat at least two. Copies add "
                                       f"{trigger['drawn']:.2f} cards from the library and return {trigger['returned']:.2f} "
                                       "creatures to hand per start. Cast triggers happen only on the original.")
            details["speed"] += (f" In {trigger['sameTurn']:.1%} of all starts, at least two evocations share "
                                 "one turn's mana. Each cast requires a fresh payment.")
            if trigger["loop"]:
                details["winCondition"] += (f" In {trigger['loop']:.1%} of all starts, a returned creature can "
                                            "pay for another cycle. A loop needs a separate way to win.")
            if trigger["respond"]:
                details["interaction"] += (f" In {trigger['respond']:.1%} of all starts, a response remains available "
                                           "to protect the commander against one targeted removal spell during the "
                                           "first evocation. This check adds no separate points.")
        elif trigger["kind"] == "typedTeam":
            details["winCondition"] += (f" By turn seven, {trigger['team']:.1%} of starts field three or more "
                                        f"matching creatures. The shared bonus adds {trigger['bonusPower']:.2f} attacking "
                                        "power per start before blockers.")
        elif trigger["kind"] == "landTypes":
            details["speed"] += (f" Land types supply extra mana in {trigger['productive']:.1%} of starts "
                                 f"on turn seven, averaging {trigger['extra']:.2f} additional mana across all starts.")
        elif trigger["kind"] == "reveal":
            details["consistency"] += (f" By turn {trigger['turn']}, {trigger['active']:.1%} of starts pay for the commander"
                                       f" and {trigger['repeat']:.1%} allow a first attack if it survives.")
            if trigger["active"]:
                details["consistency"] += (f" On entry, {trigger['entrySpell']:.1%} of reveals qualify for a free spell,"
                                           f" {trigger['entryLand']:.1%} put a land in tapped and {trigger['entryDraw']:.1%} draw instead.")
            details["speed"] += (f" Entry and the first attack save {trigger['saved']:.2f} spell mana and add"
                                 f" {trigger['lands']:.2f} mana lands per start, including failed starts.")
        elif trigger["kind"] == "deploy":
            if "attack" in trigger:
                details["speed"] += (f" By turn seven, entry and the first attack put {trigger['cards']:.2f} "
                                     f"creatures into play per start, worth {trigger['saved']:.2f} mana on average.")
                details["winCondition"] += (f" The commander enters in {trigger['entered']:.1%} of starts "
                                            f"and attacks in {trigger['attack']:.1%} by turn seven.")
            else:
                details["winCondition"] += (f" A {trigger['sample']}-card look finds a {trigger['subtype']} "
                                        f"in {trigger['hit']:.1%} of random samples.")
        elif trigger["kind"] == "explore":
            details["consistency"] += (f' By turn seven, exploration puts {trigger["cards"]:.2f} lands '
                                       'into hand on average. Each land leaves the library.')
            details["winCondition"] += (f' Separate from drawn payoffs, {trigger["hit"]:.1%} of starts have '
                                        f'an attack-ready {trigger["subtype"]} grown through exploration by turn seven.')
        elif trigger["kind"] == "station":
            details["consistency"] += (f" Station and pay for the land sacrifice on turn {trigger['turn']} "
                                       f"in {trigger['hit']:.1%} of starts. Replace the land in "
                                       f"{trigger['replace']:.1%} of all starts.")
            if "drain" in trigger:
                details["winCondition"] += (f" By turn seven, {trigger['charged']:.1%} of starts reach "
                                            f"{trigger['threshold']} charge counters and {trigger['drain']:.1%} "
                                            "sacrifice a land with the life loss ability active.")
            details["speed"] += (f" Extra spells drawn after replacing a sacrifice offset "
                                 f"{n['landActions']:.2f} slots of the spell density penalty.")
        elif trigger["kind"] == "recover":
            if "attack" in trigger:
                details["consistency"] += (f" By turn seven, {trigger['attack']:.1%} of starts allow a first attack "
                                           f"and {trigger['secondAttack']:.1%} allow a second. Together they return "
                                           f"{trigger['cards']:.2f} lands per start, assuming the commander survives.")
            else:
                details["consistency"] += (f" Starting with an empty graveyard, the first attack mills a mana land "
                                           f"in {trigger['hit']:.1%} of samples. Another attack needs the commander to survive.")
            if resource_roles.graveyard_tokens(leaders[0]["text"].lower()):
                details["winCondition"] += " Removing several graveyard cards together triggers token creation once."
        else:
            details["speed"] += (f" Natural lands and two spells allow a potential copy on turn {trigger['turn']} "
                                 f"in {trigger['hit']:.1%} of deals, assuming a valid target.")
    discount = report.get("commanderDiscount")
    if discount:
        details["speed"] += (f" After casting the commander, a discount makes an extra spell affordable "
                            f"on turn {discount['turn']} in {discount['gain']:.1%} of deals.")
    # Oracle IDs survive swapping a printing. Never rely on ordering in a cached report.
    evidence = {key: list(dict.fromkeys(cards[i]["oracleId"] for i in groups[key]))
                for key in EVIDENCE if groups[key]}
    if empty:
        # Keep the verified role available in card drilldowns. The weighted
        # slot was already included by scoring_profile's timing calculation.
        evidence["alternate"] = sorted(set(evidence.get("alternate", ())) | empty.keys())
    evidence["combo"] = sorted({oid for kind in ("pairs", "setupPairs")
                                 for pair in snapshot["combos"].get(kind, ()) for oid in pair["ids"]})
    units = {c["oracleId"]: round(report["weights"][i], 6) for i,c in enumerate(cards)}
    responses = {cards[i]["oracleId"]: dict(
                     face=action.face, method=action.method, ready=action.ready, cost=action.cost,
                     label=action.label, weight=round(report["answer_weights"][i], 6))
                 for i,action in report["responses"].items()}
    removals = {cards[i]["oracleId"]: dict(
                    **route.__dict__, first=route.first, total=route.total,
                    weight=0 if route.kind=="optional" else round(report["answer_weights"][i],6))
                for i,route in report["removals"].items()}
    support = {cards[i]["oracleId"]: dict(
                   reasons=reasons, access=round(report["access"][i], 4),
                   base=round(profile.slot_weight(cards[i], use_rank), 6))
               for i,reasons in report["reasons"].items()}
    engines = {cards[i]["oracleId"]: dict(labels=labels, weight=round(report["engine_units"][i], 6),
                                     recovery=report["recovery"].get(i))
               for i, labels in report["engines"].items()}
    damage = {cards[i]["oracleId"]: item for i,item in report["damage"].items()}
    production = {cards[i]["oracleId"]: rows for i, rows in report["production"].items()}
    saga_engines = {cards[i]["oracleId"]: item for i, item in report["saga_engines"].items()}
    # Apply early progress once, to the two relevant profile axes. Scores,
    # comparisons, swaps and automatic brackets all use the resulting axes.
    observed = None
    try:
        observed = competitive.evidence(snapshot, evidence, responses)
        competition = competitive.adjustment(snapshot, evidence, responses, observed=observed,
                                             color_coverage=n.get("colorCoverage", 1.),
                                             payment_tests=(report.get("manaBase") or {}).get("tests"))
    except (KeyError, TypeError, ValueError, IndexError, AttributeError, ArithmeticError):
        competition = None
    route_windows = None
    if observed is not None and report.get("manaBase"):
        try:
            route_windows = finish_pace.measure(snapshot, observed, evidence, session=mana_session)
            finish_pace.constrain(competition, route_windows)
        except (KeyError, TypeError, ValueError, IndexError, AttributeError, ArithmeticError):
            route_windows = None
    projected = axes.copy()
    combo_ids = set(evidence["combo"])
    if competition:
        combo_ids.update(competition.get("pieces", ()))
        for key in ("consistency", "winCondition"):
            projected[key] = round(axes[key] + (10-axes[key])*competition["fraction"], 2)
    try:
        limits = profile.symbol_limits(cards, groups, report.get("manaBase"), combo_ids, projected)
    except (KeyError, TypeError, ValueError, IndexError, AttributeError, ArithmeticError):
        limits = {}
    # Use the same constraint on both sides of the early access comparison.
    original = axes.copy()
    for key, item in limits.items():
        axes[key] = min(axes[key], item["limit"])
        projected[key] = item["limit"]
        details[key] += (f" Even by turn seven, {1-item['bySeven']:.0%} of funded costs in this group "
                         "still lacked the required mana symbols.")
    # Compare two windows. Opening speed stands on its own. At turn
    # seven, only the surplus over the unboosted finishing axis depends
    # on reaching a payoff. Keep the early competitive adjustment separate.
    limited = axes.copy()
    progress = None
    if route_windows is not None:
        try:
            progress = finish_pace.assess(route_windows, access, report.get("commanderTrigger"),
                                          requirements, axes["speed"], axes["winCondition"])
        except (KeyError, TypeError, ValueError, IndexError, AttributeError, ArithmeticError):
            progress = None
    if progress:
        axes["speed"] = projected["speed"] = progress["speed"]
        if axes["speed"] != limited["speed"]:
            details["speed"] += (f" Opening speed {progress['opening']:.2f}. By turn seven, the strongest "
                f"measure of progress toward a finish covers {progress['coverage']:.1%} of starts. "
                f"That brings speed to {progress['speed']:.2f}.")
    weighted, base_power = combine()
    power = base_power
    before = axes.copy()
    if competition:
        axes.update(projected)
        changes = {k:round(axes[k]-before[k],2) for k in ("consistency","winCondition")}
        weighted, power = combine()
        competition.update(power=power, delta=round(power-base_power, 2), changes=changes)
        details["consistency"] += " Early access includes acceleration, a response and progress toward a finish."
        details["winCondition"] += " " + " · ".join(competition["routes"]) + "."
        if competition["condition"]:
            details["winCondition"] += " " + competition["condition"]
    components = {}
    for (key, (base, terms)), row in zip(profile.COEFFICIENTS.items(), profile.inputs(n), strict=True):
        parts = [("Calibration intercept", base)] + [(label, coefficient*x)
            for (label, coefficient), x in zip(terms, row, strict=True) if x]
        raw = sum(value for label, value in parts)
        gap = original[key] - raw
        if abs(gap) >= .005:
            parts.append(("Coverage, limits and rounding", gap))
        if original[key] != limited[key]:
            parts.append(("Missing mana symbols through turn seven", limited[key]-original[key]))
        if before[key] != limited[key]:
            parts.append(("Speed without a reachable finish", before[key]-limited[key]))
        if axes[key] != before[key]:
            parts.append(("Early route access", axes[key]-before[key]))
        components[key] = [(label, round(value, 6)) for label, value in parts]
    before_bonus = _power(weighted)
    modifier = dict(count=changers, nominal=round(bonus,8), before=before_bonus,
                    delta=round(power-before_bonus,2))
    pace = None
    if power >= 7.9 and not pairs and max(snapshot["guidance"]["current"]["over"],default=0)<3:
        try:
            pace = competitive.setup_pace(cards, observed, removals, closing, windows, competition)
        except (KeyError, TypeError, ValueError, IndexError, AttributeError, ArithmeticError):
            pass
    bracket, reasons = _bracket(snapshot, power, pairs, pace)
    return dict(**axes, power=power, basePower=base_power, competitive=competition, commanderDiscount=discount,
                commanderDefense=defense, boardRecovery=rebuild, bracketPace=pace, finishPace=progress, gameChangerBonus=modifier, winRequirements=requirements, emptyPressure=empty,
                colorReference=profile.COLOR_REFERENCE, symbolLimits=limits, commanderTrigger=report["commanderTrigger"],
                bracket=bracket, restrictions=reasons, details=details,
                roleWeights=units, topCardPlan=report["topPlan"], damageRoutes=damage, finishWindows=windows, manaBase=report['manaBase'], conditionalFaces=gated, sagaEngines=saga_engines, engines=engines, tokenBatches=production, payoffEffects=effects, payoffAccess=round(access, 6), rampSources=mana, responses=responses, removalActions=removals, components=components, commanderSupport=support,
                effectiveSupport=round(n["commanderSupport"], 2), themeSupport=round(n["synergy"], 2),
                evidence=evidence, rankContext=context, weightedScore=round(weighted, 5), ranked=n["ranked"],
                nonlands=n["spells"], modelVersion=VERSION, checked=datetime.now(timezone.utc).isoformat())
