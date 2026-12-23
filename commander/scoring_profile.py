"""Mechanics and evidence for the optional Deckadence score.

Rank bands and matched theme counts follow ScrollVault's "Inside Our Commander
Bracket Calculator", layers 5-6. Role multipliers, the opportunities we detect,
and the fit to observed ratings are Deckadence estimates. Rank does not measure
commander-specific EDHREC Lift.
"""
import re
from math import comb, sqrt
from collections import defaultdict

from .conditional_support import conditional
from .strategy_support import support, multiplies_trigger
from . import board_recovery, commander_defense, commander_triggers, commander_discounts, mana_lands, damage_pressure, finish_windows, mana_base, protection, removal as interaction, resource_roles, spell_modes
from .stack_answers import response
from .token_batches import batches
from .saga_timing import backups
from .mana_support import payment
from .graveyard_routes import castable_faces, routes as recovery_routes


def rank_points(rank):
    """ScrollVault, Inside Our Commander Bracket Calculator, layer 6."""
    if type(rank) is not int or rank <= 0:
        return None
    return sum(rank <= limit for limit in (100, 500, 1500, 4000))


def has_free_alternative(card):
    """Recognize self-casting alternatives, excluding free casts of other spells."""
    text = (card.get("text") or "").lower()
    return bool(re.search(
        r"exile (?:a|an) \w+ card from your hand rather than pay this spell.s mana cost|"
        r"if you control a commander, you may cast this spell without paying its mana cost", text))


def slot_weight(card, use_rank=True, *, payment=None):
    """Local conversion to role units. A two-mana, two-point card is one unit."""
    if payment is None and "Land" in card["type_line"].split(" // ")[0]:
        return 1.0
    points = rank_points(card.get("edhrec_rank")) if use_rank else None
    popularity = 1 if points is None else (6 + points) / 8
    cost = spell_modes.minimum(card) if payment is None else payment
    if cost is None:
        return popularity
    faces = card.get("faces_json") or ()
    if payment is None and card.get("layout") in ("split", "adventure") and faces:
        cost = min((f["mana_value"] for f in faces if f.get("mana_value") is not None), default=cost)
    if payment is None and "{X}" in (card.get("mana_cost") or ""):
        cost += 1
    if cost == 0 and not card.get("mana_cost") and "Suspend" in (card.get("keywords") or ()):
        cost = 4
    efficiency = sqrt(3 / (1 + max(0, cost)))
    if has_free_alternative(card):
        # Give partial credit for access to a conditional free cast. Neither
        # route is guaranteed, and printed MV still determines the mana curve.
        efficiency = (efficiency + sqrt(3)) / 2
    return popularity * efficiency


# The weaker side of a theme limits the support it can provide.
THEMES = (("sacrifice", "death"), ("counters", "counterPayoff"), ("army", "team"),
          ("landPlay", "landfall"), ("blink", "enters"), ("mill", "recur"),
          ("cheatCreature", "big"), ("fuel", "castPayoff"), ("artifacts", "artifactPayoff"),
          ("enchantments", "enchantPayoff"), ("gear", "gearPayoff"), ("tax", "reducer"),
          ("life", "lifePayoff"), ("wheel", "wheelPayoff"))


def collect(cards, commanders, ramp_ids, payoffs, pairs, distinct, use_rank=True, report=None, *, assisted=None, unmet=(), timed=None, mana_session=None):
    """Group actual card slots. Counts within each group are disjoint by slot."""
    assisted = assisted or {}
    groups = defaultdict(list)
    matches = conditional(cards, commanders)
    exchange = max((m.exchange for m in matches.values()), default=0)
    secondary = 0.
    responses = {}
    removals = {}
    payments = {}
    engines = {}
    production = {}
    windows = {}
    size = sum(c["quantity"] for c in cards if c["role"] == "main")
    saga_engines = backups(cards, commanders, size)
    lands, costs = [], []
    colors = {color for c in commanders for color in (c.get("color_identity_json") or [])}
    for i, card in enumerate(cards):
        line = card["type_line"].lower().split(" // ")[0]
        raw = card.get("text") or ""
        t = raw.lower()
        if card.get("oracleId") in unmet:
            t = t.replace("you win the game", "")
        mv = spell_modes.minimum(card)
        tags = card.get("roleTags") or {}
        flat = {tag for values in tags.values() for tag in values}
        leader = card["role"] in ("commander", "partner")
        land = "land" in line
        cheap = mv is not None and mv <= 2 and "{X}" not in (card.get("mana_cost") or "")
        fast = "instant" in line or "Flash" in (card.get("keywords") or ())
        creature = "creature" in line
        def has(pattern):
            return bool(re.search(pattern, t))
        def record(label, match):
            if match:
                groups[label].extend([i] * card["quantity"])
            return bool(match)
        if land:
            lands.extend([card] * card["quantity"])
            # Apply the same optional life payment as the curve solver.
            life = mana_lands.entry_life(t)
            record("tapped", not life and has(r"enters (?:the battlefield )?tapped"))
            record("live", (life or not has(r"enters (?:the battlefield )?tapped(?! unless)")) and bool(card.get("produces")))
            record("fetch", "Land search" in tags)
            record("fix", len(set(card.get("produces") or ()) & set("WUBRG")) > 1 or "Land search" in tags)
        elif mv is not None:
            costs.extend([mv] * card["quantity"])
            record("twoThree", 2 <= mv <= 3)
            record("cheap", cheap)
            record("one", mv == 1)
        if id(card) in ramp_ids:
            record("ramp", True)
            record("early", cheap)
            record("reducer", any(s.startswith("cost-reducer") for s in flat))
            payments[i] = payment(cards, i, size)
            record("fast", payments[i].ability.fast)
        tutor = record("tutor", "Tutors" in tags and "Land search" not in tags)
        draw = record("draw", not land and "Card draw" in tags)
        engine = record("engine", draw and ("draw-engine" in flat or "repeatable-pure-draw" in flat))
        record("dig", not land and (draw or tutor or has(
            r"(?:look at|reveal) the top [^.\n]*cards? of your library\.? (?:you may )?put [^.\n]*into your hand|"
            r"look at the top [^.]*put [^.]*into your hand|exile the top [^.]*your library.*you may (?:play|cast)")))
        record("leadDraw", leader and (draw or tutor or has(r"exile the top .+your library.*you may (?:play|cast)")))
        record("earlyDraw", cheap and (draw or tutor))
        action = response(card)
        if action:
            responses[i] = action
        counter = record("counter", action and action.method == "counter")
        record("broadCounter", action and action.broad)
        record("modes", (action or "Interaction" in tags or "Board wipes" in tags) and has(r"choose (?:two|one or more|one or both|three|up to two)"))
        # Returning a spell is different from countering it. Both can interrupt a play.
        bounce = record("stack", action and action.method == "return")
        record("otherStack", action and not (counter or bounce))
        tax = record("tax", not counter and has(r"can.t attack (?:you(?: or planeswalkers you control)?|planeswalkers you control) unless|"
                                r"spells? (?:your )?opponents cast cost .+ more|"
                                r"(?:players?|opponents?) can.t (?:cast|activate|draw|search)|"
                                r"can.t (?:cast|play) more than one"))
        hate = record("hate", resource_roles.graveyard_interaction(t))
        wipe = record("wipe", "Board wipes" in tags)
        tagged = not action and not wipe and ("Interaction" in tags or interaction.missing_tag(card))
        route = interaction.removal(card) if tagged else None
        if route:
            removals[i] = route
        optional = record("optional", route and route.kind == "optional")
        removal = record("spot", tagged and not optional)
        immediate = removal and route and route.immediate and not route.limited
        if record("answer", action or hate or tax or wipe or removal):
            if action:
                record("quick", action.ready)
                record("cheapAnswer", action.ready and action.cost is not None and action.cost <= 2)
            elif removal:
                low = immediate and route.price is not None and route.price <= 2 and not route.x
                record("quick", immediate and (low or route.instant))
                record("cheapAnswer", low)
            else:
                record("quick", not land and (cheap or fast))
                record("cheapAnswer", not land and cheap and not (creature and has(r"whenever|: ") and not fast))
        save = record("protect", not protection.harmful(t) and ("Protection" in tags or has(
            r"(?:target .+|creatures you control|permanents you control) (?:gain|gains|have|has) (?:hexproof|indestructible|protection from)|"
            r"target [^.\n]*you control phases out|\b(?:spells(?: you control)?|that spell) can.t be countered|"
            r"return (?:a |target )?creature you control to its owner.s hand")))
        replay = record("replay", resource_roles.replay_mode(t))
        recur = record("recur", "Recursion" in tags or replay or has(
            r"(?:may (?:cast|play)|return) [^.\n]*from your graveyard"))
        sustain = record("life", not land and has(r"\blifelink\b|\byou gain (?:\d+ life|x life|that much life|life equal to)\b"))
        record("leadRecover", leader and (recur or save))
        record("recovery", save or recur or action or tax or sustain)
        record("lock", has(r"(?:^|\n)spells can.t be countered"))
        # Count real ways to pressure opponents, including repeated triggers.
        spell_trigger = has(r"whenever you cast (?:or copy )?(?:an? (?:instant|noncreature|sorcery)|your (?:first|second) spell)")
        tokens = batches(card)
        if tokens:
            production[i] = tokens
        army = record("army", tokens or (creature and resource_roles.replicates(t)) or has(r"create(?:s)? [^.\n]*creature tokens?") and not has(r"(?:controller|opponent) creates") and
                      (spell_trigger or has(r"whenever|at the beginning|: create|creature tokens\b")))
        burn = record("burn", has(r"(?:damage to each opponent|each opponent loses|damage to each player|"
                                  r"whenever [^.\n]*(?:enters|dies)[^.\n]*loses? [^.\n]*life)"))
        turns = record("turns", has(r"\btake (?:an?|two) extra turns?\b") or
                       ("additional combat phase" in t and not finish_windows.opponent_combat(t)))
        alternate = record("alternate", (card.get("oracleId") not in unmet and has(r"\byou win the game\b"))
                           or has(r"target (?:player|opponent) loses the game"))
        mass = record("team", has(r"(?:creatures|[a-z]+s) you control (?:have|gain|get) (?:double strike|trample|flying|\+)|"
                                  r"(?:counter|counters) on each creature you control|creatures you control (?:get|gain) [^.\n]*trample"))
        power = str(card.get("power") or "")
        beater = record("beater", creature and ((power.isdigit() and int(power) >= 5)
                        or ("*" in power and has(r"power (?:and toughness )?(?:is|are) (?:each )?equal"))))
        cast = record("spell", spell_trigger and (army or burn or has(r"\+[1-9x]/\+|double|twice")))
        payoff = record("payoff", id(card) in payoffs and not (spell_trigger and (engine or "Ramp" in tags) and not (cast or army or burn)))
        extra = matches.get(i)
        conditional_pressure = bool(extra and extra.pressure)
        support_plan = saga_engines.get(i)
        if support_plan:
            record("sagaEngine", True)
        if (conditional_pressure or support_plan) and not payoff:
            secondary += max(extra.access if conditional_pressure else 0.,
                             support_plan["support"] if support_plan else 0.) * card["quantity"]
            record("conditional", conditional_pressure)
        forced_combat = leader and "goad" in t and "attacks," in t and "suspected creatures" in t
        win = record("threat", army or burn or turns or alternate or mass or beater or cast or payoff
                     or conditional_pressure or support_plan or forced_combat)
        record("leadWin", leader and (win or has(
            r"copy that spell|(?:enter|attack)[^.\n]*without paying|put [^.\n]*creature card [^.\n]*onto the battlefield|"
            r"put a \+1/\+1 counter on [^.\n]*for each|creatures? you control assigns? combat damage")))
        early = win and not land and mv is not None and mv<=4
        if id(card) in assisted and not (army or burn or turns or alternate or mass or beater or cast):
            early = early and assisted[id(card)] <= 4
        # Keep the casting role of e.g. an evasive attacker independent
        # from an unverified alternate-win clause printed on that card.
        pressure_card = dict(card,text=t) if card.get("oracleId") in unmet else card
        gate = finish_windows.window(pressure_card) if payoff or alternate or turns else None
        if gate:
            windows[i] = gate
            # A low printed cost is not an early win condition. Preserve
            # independent early pressure, e.g. a separate token ability.
            if not (army or beater or cast):
                early = early and not gate["condition"] and gate["earliest"] is not None and gate["earliest"]<=4
            gate["early"] = bool(early)
        record("earlyThreat", early)
        record("cheat", has(r"without paying (?:its|their|that spell.s) mana cost|put (?:a|an|any number of) [^.\n]*"
                            r"(?:creature|permanent|artifact) card [^.\n]*onto the battlefield"))
        # Rules that operate from the command zone or turn setup into another spell.
        reanimate = ("under their control" not in t and any(re.search(
            r"return [^.\n]*creature card[^.\n]*from [^.\n]*graveyard[^.\n]*to the battlefield",
            (face.get("oracle_text") or face.get("text") or "").lower()) for face in castable_faces(card)))
        free = has(r"without paying (?:its|their|that spell.s) mana cost")
        copy = has(r"copy (?:it|that spell|target [^.\n]*(?:instant|sorcery|spell))|gain offspring")
        imported = resource_roles.imports_creature(t)
        if copy or reanimate or free or imported:
            engines[i] = [name for present, name in (
                (copy, "Copy effect"), (free, "Cast without paying the mana cost"),
                (imported, "Assimilate a creature from a library"),
                (reanimate, "Return from graveyard to battlefield")) if present]
        record("leadMana", leader and (reanimate or free or copy or imported or
               has(r"put [^.\n]*creature card [^.\n]*onto the battlefield")))
        record("leadCopy", leader and copy)
        record("top", has(r"top of your library in any order|on top of your library|surveil \d+|scry \d+"))
        record("proactive", not land and not leader and (free or reanimate or copy or tutor or engine))
        effect = route.rule.lower() if route else t
        broad = removal and not (route and route.limited)
        record("exile", broad and re.search(r"exile (?:up to [^.]* )?(?:target|all)",effect))
        record("hard", broad and re.search(r"(?:destroy|exile|return) (?:up to [^.]* )?(?:target|all)",effect))
        record("reactive", not land and ((action and action.ready) or (immediate and route.instant)))
        counters_abilities = record("abilityCounter", action and action.abilities)
        flexible_counter = counters_abilities and counter
        record("flex", not land and (flexible_counter or ((wipe or broad) and has(
            r"choose (?:one|two)|target (?:nonland )?permanent|(?:destroy|exile) (?:target |all )?artifacts? or"))))
        record("alternative", not land and (action or removal or wipe or save)
               and has_free_alternative(card))
        record("magecraft", has(r"whenever you cast or copy an instant or sorcery"))
        record("reload", (recur or engine) and not leader and mv is not None and mv<=3)
        record("refill", not land and (tutor or engine or replay or has(r"draw (?:[a-z]+|x) cards")))
        scaled = record("scaling", resource_roles.scales(t, win))
        extra = "proliferate" in resource_roles.rules(t)
        record("valueScaling", scaled or resource_roles.scales_value(t))
        record("counterTarget", resource_roles.counter_target(t, line))
        record("counterSetup", extra and not scaled)
        record("timeTarget", resource_roles.time_target(t))
        record("timeSetup", "time travel" in resource_roles.rules(t))
        record("burst", "Storm" in (card.get("keywords") or ()) or
               (not leader and multiplies_trigger(card,commanders)) or has(r"copy that spell for each|double (?:the )?number of"))
        record("removalDamage", not optional and not (route and route.limited) and has(r"deals? [^.\n]*damage to (?:each creature|any target|target creature|target permanent|each other creature)"))
        record("wrathSave", save and protection.protects_team(t))
        record("sacrifice", has(r"sacrifice (?:another|a|an|one or more) (?:other )?(?:creature|artifact)[^.\n]*:"))
        record("death", has(r"whenever [^.\n]*(?:dies|you sacrifice|creatures? .*die\b)"))
        record("counters", has(r"(?:put|with) [^.\n]*\+1/\+1 counter"))
        record("counterPayoff", has(
            r"\bproliferate\b|(?:for each|number of) \+1/\+1 counters?|"
            r"(?:whenever|if) (?:you (?:would )?put |(?:one or more |a )?\+1/\+1 counters? (?:are|is) )[^.\n]*|"
            r"(?:each creature|creatures?) [^.\n]*with (?:a |an? \+1/\+1 )counter\b") and
            has(r"\+1/\+1 counter|proliferate|with a counter"))
        record("landPlay", "Land search" in tags or "additional land" in t)
        record("landfall", "landfall" in t or "whenever a land you control enters" in t)
        record("blink", has(r"exile [^.\n]*(?:creature|permanent)[^.\n]*you control[^.\n]*[.,] ?then return"))
        record("enters", creature and has(r"(?:when|whenever) [^.\n]*enters"))
        record("mill", has(r"\bmill (?:\w+|x)\b|discard (?:a card|two cards|your hand)"))
        record("cheatCreature", reanimate or has(r"put [^.\n]*creature card[^.\n]*onto the battlefield"))
        record("big", creature and mv is not None and mv >= 6)
        record("fuel", "instant" in line or "sorcery" in line)
        record("castPayoff", spell_trigger or has(r"\bprowess\b|whenever you cast or copy"))
        record("artifacts", "artifact" in line)
        record("artifactPayoff", has(r"affinity for artifacts|metalcraft|artifacts? you control|whenever [^.\n]*artifact|target artifact you control"))
        record("enchantments", "enchantment" in line)
        record("enchantPayoff", has(r"constellation|whenever [^.\n]*enchantment|enchantments you control|"
                                     r"for each enchantment|enchantment spells you cast"))
        record("gear", "equipment" in line or "aura" in line)
        record("gearPayoff", has(r"whenever [^.\n]*(?:equipment|equipped|aura|enchanted)|for each (?:equipment|aura)"))
        record("lifePayoff", has(r"(?:whenever|if) you (?:would )?gain life"))
        record("wheel", has(r"each player [^.\n]*discards? [^.\n]*hand"))
        record("wheelPayoff", has(r"whenever [^.\n]*(?:draws a card|discards a card)"))
    # Copies, free casts and reanimation can overlap. Keep one role per
    # physical slot. A graveyard route needs the right card and enough mana.
    recovery = recovery_routes(cards, size, len(lands))
    for i, route in recovery.items():
        engines.setdefault(i, [])
        if "Return from graveyard to battlefield" not in engines[i]:
            engines[i].append("Return from graveyard to battlefield")
    engine_units = {}
    for i, labels in engines.items():
        if i in recovery and len(labels) == 1:
            engine_units[i] = recovery[i]["access"] or 0.
        else:
            engine_units[i] = 1.
    groups["casting"] = [i for i, weight in engine_units.items() if weight
                         for _ in range(cards[i]["quantity"])]
    counts = defaultdict(int, {name:len(ids) for name,ids in groups.items()})
    if groups["counterSetup"] and groups["counterTarget"]:
        # Enablers improve existing counter threats only when drawn together.
        # Neither the same slot nor the same effect can be its own payoff.
        targets = groups["counterTarget"]
        for i in groups["counterSetup"]:
            chance = resource_roles.counter_access(cards, [j for j in targets if j != i], size)
            if i not in groups["valueScaling"]:
                counts["valueScaling"] += chance
            if re.search(r"whenever |proliferate x times", resource_roles.rules(cards[i].get("text") or "")):
                counts["scaling"] += chance
    for i in groups["timeSetup"]:
        if i not in groups["valueScaling"]:
            targets = [j for j in groups["timeTarget"] if j != i]
            counts["valueScaling"] += resource_roles.counter_access(cards, targets, size)
    plan = resource_roles.top_card_plan(cards, commanders, set(groups["threat"]), payments)
    if plan:
        # Qualify the existing free-cast credit by the odds of useful output.
        # Drawing the miss still counts under card draw.
        counts["leadMana"] += (plan["spell"] + plan["land"]) * (1 + plan["repeat"]) - 1
        counts["topPressure"] = plan["pressure"]
    counts["casting"] = sum(engine_units[i] for i in groups["casting"])
    counts["fast"] = sum(payments[i].coverage for i in groups["fast"])
    # The old calibration stopped distinguishing cheap interaction at five.
    # Above five, extend it by the relative chance of drawing at least one
    # in the first ten. The commander is never a natural library draw.
    cheap = sum(cards[i]["role"] == "main" for i in groups["cheapAnswer"])
    if cheap > 5 and size >= 10:
        total = comb(size, 10)
        counts["cheapAccess"] = 5*(comb(size-5, 10)-comb(size-cheap, 10))/(total-comb(size-5, 10))
    counts.update(land=len(lands), spells=len(costs), curve=sum(costs)/max(len(costs),1),
                  leader=min(c["mana_value"] if c.get("mana_value") is not None else 10 for c in commanders),
                  pairs=len(pairs), lines=distinct)
    affinity, reasons = support(cards, commanders, len(lands), set(groups["early"]), payments=payments)
    for i, match in matches.items():
        affinity[i] = max(affinity.get(i, 0.), match.access)
        reasons.setdefault(i, []).append(match.reason)
    # Conditional pressure is a win-condition input only. It adds neither
    # a speed nor a consistency bonus for drawing a possible combat target.
    counts["conditionalPressure"] = secondary
    # A card which only converts the commander's resource into pressure
    # contributes according to access, even if its own cost is very low.
    for i in groups["payoff"]:
        if id(cards[i]) in assisted and i in affinity:
            counts["payoff"] -= 1 - affinity[i]
    if exchange:
        counts["leadMana"] = max(counts.get("leadMana", 0), exchange)
        counts["casting"] = counts.get("casting", 0) + exchange
    weights = [slot_weight(card, use_rank) for card in cards]
    for i, access in affinity.items():
        # A supported specialist can recover its popularity discount up to
        # neutral. Never penalize an existing staple or stack matches.
        neutral = slot_weight(cards[i], use_rank=False)
        weights[i] += access * max(0., neutral - weights[i])
    # Use the actual response face for stack-related weights. Other roles
    # retain their original weight, even when they share the same slot.
    answer_weights = weights.copy()
    for i, action in responses.items():
        card = cards[i]
        faces = card.get("faces_json") or ()
        if len(faces) > 1:
            face = faces[action.face]
            spell = dict(card, faces_json=[], mana_cost=face.get("mana_cost"),
                         mana_value=face.get("mana_value"), type_line=face.get("type_line") or "",
                         text=face.get("oracle_text") or "")
            base = slot_weight(spell, use_rank)
            neutral = slot_weight(spell, use_rank=False)
            answer_weights[i] = base + affinity.get(i, 0.) * max(0., neutral - base)
    # Price a removal ability at its first use. Do not let a cheap second
    # face or the land slot hide an activation, and count X=1 only once.
    for i, route in removals.items():
        if route.total is None or route.kind == "optional":
            continue
        card = cards[i]
        base = slot_weight(card, use_rank, payment=route.total)
        neutral = slot_weight(card, False, payment=route.total)
        answer_weights[i] = base + affinity.get(i, 0.) * max(0., neutral-base)
        if route.kind == "land":
            answer_weights[i] = min(1., answer_weights[i])
    # An inexpensive utility mode must not boost a more costly finisher.
    threat_weights = weights.copy()
    for i, gate in windows.items():
        if gate["kind"] == "spree":
            base = slot_weight(cards[i], use_rank, payment=gate["price"])
            neutral = slot_weight(cards[i], False, payment=gate["price"])
            threat_weights[i] = base + affinity.get(i,0.)*max(0.,neutral-base)
            gate["weight"] = round(threat_weights[i],6)
    # Allow a second spell to supply pressure only to the extent both
    # cards can be paid for in order. Existing threats keep their one slot.
    damage = damage_pressure.routes(cards,size,len(lands),recovery)
    for i,row in damage.items():
        new = i not in groups["threat"]
        units = row["access"]*threat_weights[i] if new else 0.
        row.update(units=round(units,6), accounted=not new)
        counts["conditionalPressure"] += units*cards[i]["quantity"]
    ramp_weights = weights.copy()
    for i, pay in payments.items():
        ramp_weights[i] *= pay.coverage
    if report is not None:
        report.update(topPlan=plan, payments=payments, ramp_weights=ramp_weights, weights=weights, reasons=reasons, access=affinity, exchange=exchange,
                      responses=responses, removals=removals, damage=damage, answer_weights=answer_weights,
                      engines=engines, engine_units=engine_units, recovery=recovery, production=production, saga_engines=saga_engines, windows=windows)
    for name in ("ramp", "early", "reducer", "dig", "engine", "earlyDraw", "tutor",
                 "replay", "answer", "spot", "wipe", "counter", "stack", "hate", "tax",
                 "threat", "beater", "army", "protect", "recur", "life", "refill"):
        # Retain a card's qualifying role even when it is expensive or rarely played.
        # Structural counts such as mana curve and actual combo lines stay unweighted.
        units = answer_weights if name in ("answer", "spot", "counter", "stack") else weights
        if name in ("ramp", "early", "reducer"):
            units = ramp_weights
        elif name == "threat":
            units = threat_weights
        counts[name] = sum(units[i] for i in groups[name])
    counts["stack"] += sum(answer_weights[i] for i in groups["otherStack"])
    if timed:
        for i,card in enumerate(cards):
            portion = timed.get(card["oracleId"],0.)
            if portion and i not in groups["alternate"]:
                counts["alternate"] += portion
                if i not in groups["threat"]:
                    counts["threat"] += portion*threat_weights[i]
                    counts["conditionalPressure"] += portion*threat_weights[i]
                    counts["timedThreat"] += portion
    mana = mana_base.evaluate(cards, session=mana_session)
    land_checks = (mana or {}).get("landTriggers") or {}
    # A land supplies one role unit. Remove the unavailable fraction from
    # both token and pressure counts, never from its independent mana role.
    gated = {i:land_checks[cards[i]["oracleId"]]["coverage"] for i in set(groups["army"])
             if cards[i]["oracleId"] in land_checks}
    if gated:
        lost = sum(1-gated[i] for i in groups["army"] if i in gated)
        counts["army"] = max(0.,counts["army"]-lost)
        counts["landArmyMiss"] = lost
        counts["armyVariety"] = (1. if any(i not in gated for i in groups["army"])
                                 else min(1.,counts["army"]))
        # Keep unrelated ways to apply pressure on the same physical card.
        other = set().union(*(groups[k] for k in ("beater","team","turns","alternate","burn","spell","payoff")))
        missed = [1-gated[i] for i in groups["threat"] if i in gated and i not in other]
        counts["landThreatMiss"] = sum(missed)
        counts["threat"] = max(0.,counts["threat"]-sum(missed))
    def theme_size(k):
        return len(groups[k])-(counts.get("landArmyMiss",0.) if k=="army" else 0.)
    counts["synergy"] = max(min(theme_size(a), theme_size(b),
                                 len(set(groups[a]) | set(groups[b])) // 2) for a,b in THEMES)
    counts["ranked"] = sum(c["quantity"] for c in cards if rank_points(c.get("edhrec_rank")) is not None
                           and "Land" not in c["type_line"].split(" // ")[0])
    counts["commanderSupport"] = sum(p * cards[i]["quantity"] for i,p in affinity.items())
    counts["synergy"] = max(counts["synergy"], counts["commanderSupport"])
    counts["colors"] = len(colors)
    try:
        guards = commander_defense.measure(cards,commanders,groups["answer"]) if mana else None
    except (KeyError, TypeError, ValueError, IndexError, AttributeError, ArithmeticError):
        # Missing optional face or mana evidence should never block a score.
        guards = None
    if report is not None:
        report["commanderDefense"] = guards
    if guards:
        counts["guard"] = guards["units"]
        counts["cheapGuard"] = guards["cheap"]
    try:
        trigger = commander_triggers.estimate(cards, commanders, size, mana, groups['threat'])
    except (KeyError, TypeError, ValueError, IndexError, AttributeError, ArithmeticError):
        trigger = None
    if trigger and trigger["kind"]=="explore":
        # A land into hand is card selection, never extra mana. Count
        # attack-capable creatures with counters once each, even after
        # several explores. Existing threats already have a full slot.
        counts["dig"] += trigger["cards"]
        physical = {cards[i]["oracleId"] for i in groups["threat"]}
        lead = commanders[0]["oracleId"]
        counts["leadWin"] = max(counts["leadWin"],trigger["attackers"].get(lead,0.))
        trigger["pressure"] = sum(amount for k,amount in trigger["attackers"].items()
                                  if k!=lead and k not in physical)
        counts["conditionalPressure"] += trigger["pressure"]
    elif trigger:
        counts["leadMana"] = trigger["units"]
        if trigger["kind"]=="reveal":
            # Use simulated mana and threats in place of the static land
            # assumption. Every trigger supplies one card, including a miss.
            counts["topPressure"] = trigger["pressure"]
            counts["leadDraw"] = trigger["active"]
            draw_slot = sum(weights[i] for i in groups["dig"] if cards[i] is commanders[0])
            counts["dig"] += trigger["cards"] - draw_slot
        elif trigger["kind"]=="second":
            # Only a copy of a targeted spell saves mana. A draw instead
            # is useful, but the copy trigger is not itself a finisher.
            counts["leadCopy"] = trigger["hit"]
            counts["leadDraw"] *= trigger["pair"]-trigger["hit"]
            if not set(groups["leadWin"]).intersection(groups["threat"]):
                counts["leadWin"] = 0
        elif trigger["kind"]=="station":
            # A land that replaces itself and draws a spell offsets excess
            # land density. Neither the draw nor the replacement is ramp.
            counts["landActions"] = min(max(0,counts["land"]-34),trigger["density"])
            if "drain" in trigger:
                # A draw below the second threshold cannot drain. Replace
                # the generic draw slot with the first two paid activations
                # that restore the previous turn's land count.
                counts["leadWin"] = trigger["drain"]
                counts["leadDraw"] = trigger["activated"]
                draw_slot = sum(weights[i] for i in groups["dig"] if cards[i] is commanders[0])
                counts["dig"] += trigger["paidDraws"] - draw_slot
            else:
                counts["leadDraw"] = trigger["hit"]
                counts["dig"] += trigger["cards"]
        elif trigger["kind"]=="recover":
            counts["replay"] += trigger["cards"]
        elif trigger["kind"] in ("discover","exilePlay"):
            draw_slot = sum(weights[i] for i in groups["dig"] if cards[i] is commanders[0])
            # First use contributes one available card. Additional cards
            # compete with other draw engines for the same turns.
            counts["dig"] += trigger["productive"] - draw_slot
            counts["leadDraw"] = trigger["productive"]
            counts["drawSurplus"] = max(0.,trigger["cards"]-trigger["productive"])
        elif trigger["kind"]=="evoke":
            # Only the copy's incremental resource. The original is
            # already represented by the card and its ordinary effects.
            counts["leadCopy"] = trigger["extraTriggers"]
            counts["drawSurplus"] = trigger["drawn"]
            counts["replay"] += trigger["returned"]
        elif trigger["kind"]=="typedTeam":
            counts["leadDraw"] = trigger["found"]
            counts["leadWin"] = trigger["team"]
        elif trigger["kind"]=="deploy":
            counts["dig"] += trigger["cards"]
            first = trigger.get("entryHit",trigger["active"]*trigger["hit"])
            counts["leadDraw"] = max(counts["leadDraw"],first)
            if "productive" in trigger:
                counts["leadWin"] = trigger["productive"]
    # Measure the additional ways to recover a lost creature. The
    # commander stays out of these draws and returns to the command zone.
    # An explicit self-return fee replaces its generic replay slot.
    try:
        paid_self = {i for i in groups["replay"] if "creature" in cards[i]["type_line"].lower().split()
                     and board_recovery.paid_self_only(cards[i])}
        credited = (set(groups["replay"])-paid_self).union(
            groups["casting"], groups["protect"], groups["answer"], groups["engine"])
        covered = {cards[i]["oracleId"] for i in credited}
        rebuild = board_recovery.measure(cards,commanders,covered) if mana else None
    except (KeyError, TypeError, ValueError, IndexError, AttributeError, ArithmeticError):
        rebuild = None
    if rebuild:
        tested = rebuild["cards"]
        replaced = sum(cards[i]["quantity"] for i in paid_self
                       if tested.get(cards[i]["oracleId"],{}).get("selfOnly"))
        rebuild["replaced"] = replaced
        counts["replay"] = max(0.,counts["replay"]-replaced) + rebuild["units"]
        counts["replayPart"] = -(rebuild["units"]%1)
        for i,c in enumerate(cards):
            example = tested.get(c["oracleId"])
            if example and example["seven"] and i not in groups["recovery"]:
                groups["recovery"].extend([i]*c["quantity"])
                counts["recovery"] += c["quantity"]
    if report is not None:
        report["boardRecovery"] = rebuild
        report["commanderTrigger"] = trigger
    # A commander in its own zone is never a drawn ramp slot. Credit the
    # stronger of its existing mana advantage and its on-curve discount.
    discount = None
    if counts.get("leadMana", 0) < 1:
        try:
            discount = commander_discounts.estimate(cards, commanders, size)
        except (KeyError, TypeError, ValueError, IndexError, AttributeError, ArithmeticError):
            # Incomplete optional card metadata must not lose the base score.
            discount = None
        if discount and discount["gain"] > counts.get("leadMana", 0):
            counts["leadMana"] = discount["gain"]
        else:
            discount = None
    if report is not None:
        report["commanderDiscount"] = discount
        report["manaBase"] = mana
    if mana:
        counts["manaOnCurve"] = 10 * mana["paid"]
        income = mana.get("drawWindows")
        if income:
            # The tapping engine already matched "draw for each counter".
            # Replace that generic slot with observed surplus in the same deals.
            counts["valueScaling"] -= sum(
                bool(income["cards"].get(cards[i]["oracleId"],{}).get("tap"))
                for i in groups["valueScaling"])
            counts["drawSurplus"] = max(counts.get("drawSurplus",0.),income["extra"])
        quality = mana.get("quality") or {}
        if mana.get("opening") and quality.get("scale"):
            counts["openingReliability"] = mana["opening"]["reliability"]
            # Scale relative to three actual colors of costs. A mono-color
            # deck gets no extra fixing weight, even if it has rainbow lands.
            counts["fixingDemand"] = quality["scale"] / .6
        counts["landQuality"] = quality.get("bonus",0.)
        # The generic "add for each" tag assumes all of its material is
        # available. For scaling lands, require a demonstrated board.
        for i in groups["valueScaling"]:
            credit = quality.get("cards",{}).get(cards[i]["oracleId"],{})
            if "online" in credit:
                counts["valueScaling"] -= 1-credit["online"]
        counts["valueScaling"] = max(0.,counts["valueScaling"])
        counts["fetch"] = max(0,counts["fetch"]-quality.get("deadSearches",0))
        counts["colorCoverage"] = mana["colors"] or 0.
    return counts, groups


# Inputs are ordered with the labeled coefficients below. Compare in strict mode
# so a formula change cannot silently discard a component. Root transforms give
# diminishing returns to redundancy. Ramp, tutor and combo scales use EDHcheck's
# published examples with local effective counts and disjoint combo lines.
# Mean conditional color coverage on the 29 calibration lists (cards only).
# Existing untapped-source coefficients were fitted to that mix of mana bases.
# Preserve the original scale there and cap each term at its original maximum.
COLOR_REFERENCE = .9256


def symbol_limits(cards, groups, mana, combos, projected):
    """Bound each axis by payment evidence for the slots behind it.

    Late access can only rescue an on-curve miss. No extra points accrue
    for a second mana test. Full credit requires only the original sample's
    on-curve coverage. Untested and free alternatives are left intact.
    """
    if not mana:
        return {}
    tests = mana["tests"]
    spells = {i for i,c in enumerate(cards) if "Land" not in c["type_line"].split(" // ")[0].split()}
    by_role = {
        "speed": spells,
        "consistency": set(groups["dig"] + groups["engine"] + groups["replay"] +
                           groups["top"] + groups["refill"] + groups["tutor"]),
        "interaction": set(groups["answer"]),
        "winCondition": set(groups["threat"] + groups["leadWin"]) |
                        {i for i,c in enumerate(cards) if c["oracleId"] in combos},
        "resilience": set(groups["recovery"]),
    }
    # Bound each axis first using only the on-curve results. Most decks
    # need no second solve, even for a demanding individual spell.
    pending = {}
    targets = set()
    exempt = {i for i in spells if has_free_alternative(cards[i])}
    for axis, indices in by_role.items():
        enough = missed = 0.
        costs = {}
        for i in sorted(indices):
            card = cards[i]
            key = card["oracleId"]
            n = card["quantity"]
            row = tests.get(key)
            if not row or not row["enough"] or i in exempt:
                enough += n
                continue
            enough += n*row["enough"]
            if row["enough"] > row["paid"]:
                missed += n*(row["enough"]-row["paid"])
                if row["turn"] < 7:
                    costs[key] = costs.get(key,0)+n
        if enough and 10*(1-missed/enough) < projected[axis]*COLOR_REFERENCE:
            pending[axis] = enough,missed,costs
            targets.update(costs)
    if not pending:
        return {}
    recovered = mana_base.recovered(cards,targets)
    if not targets.issubset(recovered):
        return {}
    limits = {}
    for axis,(enough,missed,costs) in pending.items():
        rescued = sum(n*recovered[key] for key,n in costs.items())
        fraction = min(1.,max(0.,1-(missed-rescued)/enough))
        ceiling = round(10*fraction/COLOR_REFERENCE,2)
        if ceiling < projected[axis]:
            limits[axis] = dict(limit=ceiling, onCurve=round(1-missed/enough,6),
                                bySeven=round(fraction,6), requested=projected[axis])
    return limits


def inputs(n):
    coverage = n.get("colorCoverage", COLOR_REFERENCE) / COLOR_REFERENCE
    potential = min(35, max(0,35-n["tapped"]) * coverage)
    # Replace the count of potentially untapped lands with actual sequences.
    # Centre both changes on 27 stock decks outside the upgrade experiment.
    # For three colors, ten points in conditional readiness or cost coverage
    # adds 0.32 or 0.30 consistency respectively. Keep old partial reports usable.
    drops = .036714 * min(30, min(n["live"],30) * coverage)
    curve = .040794 * n["manaOnCurve"]
    if "openingReliability" in n:
        weight = n["fixingDemand"]
        drops = max(0., .9702 + weight * 3.2 * (n["openingReliability"] - .8584))
        curve += weight * (.30 - .040794) * (n["manaOnCurve"] - 7.54)
    def root(k):
        # Interpolate the marginal value of the covered slot. With no
        # other producers, a 1% chance must not buy 10% of a full slot.
        miss = n.get({"army":"landArmyMiss","threat":"landThreatMiss","replay":"replayPart"}.get(k),0.)
        fraction = (-miss)%1
        if fraction:
            low=max(0.,n[k]-fraction)
            return (1-fraction)*sqrt(low)+fraction*sqrt(low+1)
        return sqrt(n[k])
    return [
        [min(10,32*n["ramp"]/max(1,n["spells"])), n["early"], n["twoThree"], n["cheap"], 6-n["curve"], max(0,8-n["leader"]),
         n["reducer"], n["fetch"], potential, n["cheat"], min(12,max(0,46-n["land"]+n.get("landActions",0))), n["lines"],
         n["leadMana"], root("casting"), n["one"], n["fast"], root("payoff"),root("burst")],
        [root("dig"), root("engine"), n["earlyDraw"], n["leadDraw"], min(10, .9*n["tutor"]), root("payoff"),
         root("replay"), curve, n.get("landQuality",0.), drops,
         max(0,6-n["curve"]), max(0,8-n["leader"]),root("top"),n["leadMana"],root("refill"),root("proactive"),sqrt(n.get("valueScaling", n["scaling"])),root("synergy"),sqrt(n.get("drawSurplus",0.))],
        [min(16,n["answer"]), min(n["cheapAnswer"],5)+n.get("cheapAccess",0), root("spot"), root("wipe"), root("counter")+root("stack"), root("hate"), root("tax"),
         n["quick"],sum(n[t]>0 for t in ("wipe","spot","counter","hate","tax")),root("hard"),root("exile"),root("reactive"),root("flex"),root("removalDamage"),root("broadCounter"),root("modes"),
         n.get("guard",0.),n.get("cheapGuard",0.)],
        [root("threat"), root("earlyThreat"), root("beater"), root("army"), n["turns"],
         root("spell"),root("team"),min(n["alternate"],2),max(n["leadWin"],n.get("topPressure",0)),min(10,3.2*n["lines"]),root("cheat"),
         n.get("armyVariety",int(n["army"]>0))+min(1.,n["alternate"])+sum(n[t]>0 for t in ("burn","team","turns","lines","spell","beater")),
         root("casting"),n["leadMana"],n["leadCopy"],sqrt(n["payoff"] + n["conditionalPressure"]),root("scaling"),min(n["magecraft"],n["lines"]),root("burst"),root("synergy")],
        [root("protect"),root("recur"),root("counter"),root("stack"),root("tax"),root("life"),n["leadRecover"],
         root("earlyDraw"),root("replay"),max(0,8-n["leader"]),root("wrathSave"),root("engine"),root("tutor"),root("reload"),root("top"),root("refill")]
    ]


# Fixed non-negative role coefficients and fitted intercepts. See
# .dev_prompts/ai_work/commander_scoring/calibrate_axes.py for the offline fit.
# No live report is read by this module. NumPy is not a runtime dependency.
COEFFICIENTS = {
    "speed": (-0.43192, (
        ("Ramp density", 0.11196),
        ("Ramp with mana value 2 or less", 0.007127),
        ("Mana values 2–3", 0.015525),
        ("Cheap spells", 0.02208),
        ("Curve", 0.086536),
        ("Commander cost", 0.013694),
        ("Reducers", 0.018933),
        ("Land search", 0.120001),
        ("Untapped potential", 0.075451),
        ("Free casts", 0.008125),
        ("Spell density", 0.1446),
        ("Combo lines", 0.146143),
        ("Commander mana advantage", 0.424756),
        ("Copies, free casts and reanimation", 0.023612),
        ("One-drops", 0.02162),
        ("Fast mana", 0.17702),
        ("Payoffs", 0.184697),
        ("Multipliers", 0.024847),
    )),
    "consistency": (1.597524, (
        ("Draw and selection", 0.03651),
        ("Draw engines", 0.039809),
        ("Early access", 0.013261),
        ("Command zone access", 0.043491),
        ("Tutors", 0.221505),
        ("Payoffs", 0.161665),
        ("Replay", 0.357826),
        ("Mana base on curve", 1.),
        ("Land quality", 0.5),
        ("Usable land drops", 1.),
        ("Curve", 0.241219),
        ("Commander cost", 0.017544),
        ("Library setup", 0.147582),
        ("Commander mana advantage", 0.308696),
        ("Refill", 0.103468),
        ("Reusable engines", 0.037815),
        ("Scaling resources and effects", 0.214138),
        ("Theme support", 0.021399),
        ("Extra cards from repeatable draw", 0.214138),
    )),
    "interaction": (0.027541, (
        ("Answers", 0.136015),
        ("Cheap answers", 0.192097),
        ("Targeted removal", 0.536441),
        ("Wipes", 0.56955),
        ("Stack interaction", 0.069073),
        ("Graveyard hate", 0.162841),
        ("Tax effects", 0.09351),
        ("Fast answers", 0.02579),
        ("Coverage", 0.05368),
        ("Direct removal", 0.209717),
        ("Exile", 0.295131),
        ("Instant responses", 0.09351),
        ("Flexible targets", 0.087443),
        ("Damage-based removal", 0.205945),
        ("Broad counters", 0.09351),
        ("Multiple modes", 0.081793),
        # Apply the existing answer and cheap-answer rates to distinct
        # affordable saves. Counterspells and removal were already counted.
        ("Commander saves", 0.136015),
        ("Saves with two mana or less held up", 0.192097),
    )),
    "winCondition": (2.567988, (
        ("Threats", 0.203212),
        ("Early threats", 0.116136),
        ("Large creatures", 0.115926),
        ("Token production", 0.106885),
        ("Extra turns or combat", 0.06827),
        ("Spell triggers", 0.090331),
        ("Team buffs", 0.126649),
        ("Alternate wins", 0.835061),
        ("Commander pressure", 0.395192),
        ("Independent combos", 0.034672),
        ("Free casts", 0.045481),
        ("Diversity", 0.116761),
        ("Copies, free casts and reanimation", 0.053225),
        ("Commander mana advantage", 0.820012),
        ("Copy commander", 0.076518),
        ("Payoffs", 0.168656),
        ("Scaling effects", 0.399999),
        ("Magecraft with combos", 0.17004),
        ("Multipliers", 0.256051),
        ("Theme support", 0.03765),
    )),
    "resilience": (4.558729, (
        ("Protection", 0.095846),
        ("Recursion", 0.071513),
        ("Counterspells", 0.214225),
        ("Other stack responses", 0.304143),
        ("Tax effects", 0.16),
        ("Life gain", 0.053177),
        ("Commander protection or recursion", 0.175151),
        ("Early access", 0.141444),
        ("Replay", 0.029129),
        ("Commander cost", 0.055646),
        ("Board protection", 0.031304),
        ("Draw engines", 0.033745),
        ("Tutors", 0.300851),
        ("Cheap recovery", 0.026226),
        ("Library setup", 0.027447),
        ("Refill", 0.036828),
    )),
}


def strength(n, groups, *, coefficients=COEFFICIENTS):
    values = {}
    for (key, (base, terms)), row in zip(coefficients.items(), inputs(n), strict=True):
        total = base + sum(x * coefficient for (_, coefficient), x in zip(terms, row, strict=True))
        # A fitted intercept alone cannot create interaction, a way to win
        # or recovery. Limit extrapolation on decks outside the fitted range.
        if key == "interaction" and not (n["answer"] or n.get("guard")):
            total = 0
        if key in ("resilience", "winCondition"):
            evidence = "recovery" if key == "resilience" else "threat"
            copies = len(groups[evidence])
            if key == "winCondition":
                copies += n["lines"] + n["leadWin"] + n.get("timedThreat",0.)
            # Sparse lists get at most the square root of natural access on
            # a ten point scale. More coverage cannot lower the ceiling.
            def limit(slots):
                return 10 * sqrt(1-comb(max(0,100-slots),14)/comb(100,14))
            miss = n.get("landThreatMiss",0.) if key=="winCondition" else 0.
            remaining = max(0,copies-miss)
            low=int(remaining)
            part=remaining-low
            total = min(total, (1-part)*limit(low)+part*limit(low+1))
        values[key] = round(min(10, max(0, total)), 2)
    return values
