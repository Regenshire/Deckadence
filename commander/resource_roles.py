"""Separate resources a deck builds from the effects that convert them into pressure."""
import re
from functools import lru_cache
from math import comb


@lru_cache(maxsize=4096)
def rules(text):
    # Reminder text for station, sunburst and proliferate describes the input.
    return re.sub(r"\([^()]*\)", "", text.lower()).strip()


def charge_driver(text):
    return bool(re.search(r"\bput [^.\n]*charge counters? on (?:up to one (?:other )?)?target artifact", text))


def charge_pressure(text, line):
    """A recipient must actually use counters on itself for a closing effect."""
    text = rules(text)
    return ("artifact" in line and ("charge counter" in text or "station" in text)
            and bool(re.search(
                r"charge counters? (?:from|on) (?:this|it)[^.\n]*(?:create [^.\n]*creature token|"
                r"you win the game|damage to (?:any target|each opponent))|"
                r"gets? \+[^.\n]*for each (?:charge )?counter on this|"
                r"(?m:^\d+\+ \| (?:flying|trample|menace|double strike))", text)))


def station_levels(text):
    text = rules(text)
    if "station" not in text:
        return ()
    return tuple(int(n) for n in re.findall(r"(?m)^(\d+)\+ \| ", text))


def land_outlet(text):
    """An action, rather than a trigger observing the action."""
    return bool(re.search(
        r"(?:^|[,:.] |you may |unless you |then |you must |\| )sacrifice "
        r"(?:a land\b|two lands|any number of (?:other )?(?:lands|permanents)|"
        r"(?:a|another) (?:nontoken )?permanent\b|an artifact, creature, enchantment, land, or planeswalker)",
        rules(text), re.M))


def land_reward(text):
    return bool(re.search(
        r"whenever (?:you sacrifice|a player sacrifices) (?:a|another|one or more) "
        r"(?:nontoken )?(?:lands?|permanents?)\b|"
        r"whenever (?:a|one or more) land cards? (?:is|are) put into (?:a|your) graveyard|"
        r"\bland cards? in (?:your graveyard|all graveyards)", rules(text)))


# A fetch is a nonbasic land card. An effect restricted to basics or
# cards an opponent owns cannot put it back into our hand or onto our board.
_FETCH_REUSE = re.compile(
    r"\b(?:you may |you can )play (?:a |one |up to \w+ )?(?:lands?|land cards?) from your graveyard\b|"
    r"\b(?:return|put) (?:all |each |a |(?:up to )?(?:one|two|three|four|five|x|\d+) (?:target )?|target )?"
    r"(?:creature or |nonbasic )?land cards? from (?:a|your) graveyard "
    r"(?:(?:on)?to the battlefield(?![^.\n]*under (?:an opponent|their))|(?:in)?to your hand)\b")


def fetch_reuse(text):
    return bool(_FETCH_REUSE.search(rules(text)))


def land_reuse(text):
    return fetch_reuse(text) or bool(re.search(
        r"play lands? from your graveyard|(?:return|put) [^.\n]*\bland cards? from (?:a|your) graveyard "
        r"(?:(?:on)?to the battlefield|(?:in)?to your hand)", rules(text)))


def extra_land(text):
    return ("play an additional land" in text
            or (land_reuse(text) and ("onto the battlefield" in text or "to the battlefield" in text))
            or bool(re.search(r"if it's a land card, you may put it onto the battlefield", text)))


def landfall(text):
    return bool(re.search(r"whenever (?:a land you control enters|a land enters [^.\n]*under your control)", rules(text)))


def land_pressure(text, commander):
    """Require both a compatible commander action and an offensive conversion."""
    text = rules(text)
    if named_lands(commander) and named_lands(text) and re.search(
            r"power and toughness are each equal|put [^.\n]*creature [^.\n]*onto the battlefield|"
            r"with x additional \+1/\+1 counters", text):
        return True
    if land_outlet(commander) and land_reward(text) and re.search(
            r"whenever (?:you sacrifice|a player sacrifices)[^.\n]*"
            r"(?:put [^.\n]*\+1/\+1 counter|create [^.\n]*(?:creature token|token that's a copy of this creature)|"
            r"damage to (?:any target|each opponent))", text):
        return True
    return bool(extra_land(commander) and landfall(text) and re.search(
        r"whenever a land[^.\n]*(?:create [^.\n]*creature token|damage to (?:any target|each opponent)|"
        r"put [^.\n]*\+1/\+1 counter|creatures you control get \+|put a creature card [^.\n]*onto the battlefield)", text))


def replicates(text):
    """Self-copying attackers can produce another attacker on subsequent turns."""
    text = rules(text)
    return bool(re.search(r"whenever this creature attacks, [^.\n]*create a token that's a copy of this creature", text)
                and not re.search(r"(?:sacrifice|exile) (?:it|that token)|except (?:it|the token)", text))


def graveyard_interaction(text):
    text = rules(text)
    return bool(re.search(
        r"\bexile (?:(?:all cards? (?:from|in)|up to [^.\n]+ from|target card (?:from|in)) "
        r"(?!your )[^.\n]*graveyard|(?:target (?:player|opponent)|each opponent).s graveyard)|"
        r"\bif a card would be put into (?:an opponent's|a) graveyard from anywhere, (?:instead exile it|exile it instead)|"
        r"\beach opponent exiles a card from their graveyard", text))


def graveyard_size(text):
    return bool(re.search(
        r"power and toughness are each equal to the number of (?:creature )?cards in "
        r"(?:all graveyards|your opponents['’] graveyards|your graveyard)\b", rules(text)))


def replay_mode(text):
    """Independent keyword or self-return with a printed mana activation."""
    return bool(re.search(
        r"(?m)^(?:flashback|retrace|jump-start|escape|aftermath|unearth|encore|disturb|dredge|harmonize|eternalize|embalm)\b|"
        r"^(?:\{(?:\d+|[wubrgc])\})+: return this card from your graveyard to (?:your hand|the battlefield)(?: tapped)?\.", text))


def replays_itself(text):
    """A return of this card, not merely some other target in the graveyard."""
    return bool(replay_mode(text) or re.search(
        r"you may cast this card from your graveyard|"
        r"(?:^|: |if you do, |, )return this card from your graveyard to (?:your hand|the battlefield)", text))



def graveyard_tokens(text):
    """One trigger per batch, not one per card exiled to pay a spell."""
    return bool(re.search(r"whenever (?:one or more cards leave|a card leaves) your graveyard, "
                          r"(?:you may )?create [^.\n]*creature token", rules(text)))


def moves_from_graveyard(text):
    """Only an action that can move a card out of its controller's graveyard."""
    rule = rules(text)
    return bool(replays_itself(rule) or re.search(
        r"(?m)^(?:delve|eternalize|embalm|escape|encore|unearth)\b|"
        r"\b(?:exile|return|put|you may cast|you may play) [^.\n;]*from your graveyard\b|"
        r"\beach player exiles all creature cards from their graveyard\b|"
        r"\b(?:choose|target) [^.\n;]*card in your graveyard\.[^\n]*return it to the battlefield\b|"
        r"\bwhenever [^.\n]*cards? are put into your graveyard from your library, put one of them onto the battlefield", rule))


def exit_payment(text, price):
    """A cast, activation or alternate graveyard play can be the bottleneck.

    For a spell already usable on entry, ignore a second, costlier ability.
    The estimate does not assume that legal graveyard targets exist.
    """
    costs = []
    for line in rules(text).splitlines():
        if not moves_from_graveyard(line):
            continue
        if re.match(r"^(?:flashback|harmonize|encore|escape|unearth|embalm|eternalize|disturb)\b", line):
            part = line
        elif ":" in line:
            part = line.split(":",1)[0]
        else:
            return price
        symbols = re.findall(r"\{(\d+|[wubrgcx](?:/[wubrgc])?)\}",part)
        if symbols:
            costs.append(sum(int(s) if s.isdecimal() else 1 for s in symbols))
    return max(price,min(costs)) if costs else price


def scales(text, threat):
    """Scaling pressure depends on output, not on the ability to add counters."""
    text = rules(text)
    return bool("melee" in text or replicates(text) or graveyard_size(text) or re.search(
        r"gets? \+\d+/\+\d+ for each [^.\n]*counter on (?:it|this)|"
        r"\+1/\+1 counters? [^.\n]*for each|power and toughness are each equal to the number of (?:differently named )?lands|"
        r"(?:creatures? [^.\n]*get|create [^.\n]*creature token)[^.\n]*for each|"
        r"for each [^.\n]*counter[^.\n]*create [^.\n]*creature token", text)
        or threat and re.search(
        r"(?<!less to cast )\bfor each\b|double the number of|(?:power is equal|where x is|counters equal to) "
        r"(?:the number of (?:nonartifact creatures destroyed|attacking creatures)|the number of land cards)|"
        r"whenever a land [^.\n]*put [^.\n]*\+1/\+1 counters?|"
        r"if you control [^.\n]*lands, create a token that's a copy of|"
        r"whenever (?:you sacrifice|a player sacrifices)[^.\n]*\+1/\+1 counter", text))


def scales_value(text):
    return bool(re.search(r"(?:add |draw |create |put |less to cast )[^.\n]*for each [^.\n]*counter|"
                          r"(?:draw |add \{)[^.\n]*for each\b|"
                          r"double the number of [^.\n]*counter|proliferate twice", rules(text)))


def time_target(text):
    return bool(re.search(r"\bsuspend \d|gains suspend|(?:put|with) [^.\n]*time counters? on", rules(text)))


def counter_target(text, line):
    text = rules(text)
    return charge_pressure(text, line) or bool(re.search(
        r"(?:enters with|put) [^.\n]*\+1/\+1 counters? on (?:it|this|each)|"
        r"whenever [^.\n]*-1/-1 counters? (?:is|are) put|"
        r"(?:gets? \+|creature token)[^.\n]*for each [^.\n]*counter|"
        r"(?:counter|counters) [^.\n]*(?:you win the game|damage to each opponent)", text))


def counter_access(cards, targets, size):
    """One other compatible pressure card among the remaining natural draws by turn seven."""
    if size < 14:
        return 0.
    if any(cards[i]["role"] != "main" for i in targets):
        return 1.
    hits = min(size-1, len(targets))
    return 1 - comb(size-1-hits, 13) / comb(size-1, 13)


def assimilates(text):
    """Only the action verb. A reference to an assimilated card does nothing by itself."""
    return bool(re.search(r"\bassimilate (?:that card|one of|up to|target|a creature|it\b)", rules(text)))


def imports_creature(text):
    # Battlefield control changes and graveyard targets are not free library hits.
    return bool(assimilates(text) and "library" in text and "creature card" in text
                and "graveyard" not in text and "opponent" in text)


def artifact_army(text):
    return bool(re.search(r"artifact creatures you control get \+[2-9x]/\+", rules(text)))


def artifact_pressure(text):
    text = rules(text)
    return bool((assimilates(text) and "graveyard" not in text) or re.search(
        r"create [^.\n]*artifact creature tokens?|"
        r"artifact creatures you control (?:get \+[2-9x]|have [^.\n]*(?:flying|double strike|menace))|"
        r"artifact creatures you control have [^.\n]*put [^.\n]*\+1/\+1 counter|"
        r"artifact creatures you control [^.\n]*create a token that's a copy of target artifact token", text))


def attack_pressure(text):
    text = rules(text)
    return bool("melee" in text or re.search(
        r"opponents? you attacked", text) and re.search(
        r"gets? \+|put [^.\n]*\+1/\+1 counter|create [^.\n]*creature token|"
        r"damage to (?:each opponent|any target)|each opponent loses|additional combat phase", text))


def entry_trigger(card):
    if "creature" not in (card.get("type_line") or "").lower().split():
        return False
    name = (card.get("card_name") or "").lower()
    names = {"this creature", name, name.split(",")[0]} - {""}
    return any(re.search(r"\bwhen(?:ever)? " + re.escape(n) +
                         r" enters(?: the battlefield)?(?: or attacks)?, (?!if [^.\n]*cast)", rules(card.get("text") or ""))
               for n in names)


def blink_creature(text):
    """Only an explicit return of our own creature. Phasing never retriggers entry."""
    return bool(re.search(
        r"exile (?:up to one |two |another )?(?:other )?target (?:nonland )?(?:creatures?|permanents?) you control"
        r"(?:\. |, then |, and then )return (?:it|that card|those cards|them) to the battlefield", rules(text)))


def named_cast(text):
    return (named_lands(text) and "top card of your library" in text
            and "without paying its mana cost" in text)


def named_lands(text):
    return "number of differently named lands you control" in text


def own_land_search(text):
    return bool(re.search(r"(?:search your library|landcycling\b)", rules(text))
                and not re.search(r"(?:opponent|controller) (?:may )?search", text))


@lru_cache(maxsize=256)
def distinct_distribution(copies, count):
    """Conditional on count land drops, sample physical lands without replacement."""
    if count <= 0 or count > sum(copies):
        return (1.,)
    ways = {(0, 0): 1}
    for quantity in copies:
        updated = ways.copy()
        for (drawn, names), weight in ways.items():
            for n in range(1, min(quantity, count-drawn)+1):
                k = (drawn+n, names+1)
                updated[k] = updated.get(k, 0) + weight * comb(quantity, n)
        ways = updated
    total = comb(sum(copies), count)
    return tuple(ways.get((count, k), 0)/total for k in range(count+1))


def top_card_plan(cards, commanders, threats, payments):
    """First look with land drops equal to printed cost. No assumed top manipulation."""
    leader = next((c for c in commanders if named_cast((c.get("text") or "").lower())), None)
    if not leader or not leader.get("mana_value"):
        return None
    lands = {}
    total = 0
    spells = []
    for i, card in enumerate(cards):
        if card["role"] != "main":
            continue
        total += card["quantity"]
        if "land" in card["type_line"].lower().split(" // ")[0].split():
            name = card["oracleId"]
            lands[name] = lands.get(name, 0) + card["quantity"]
        elif card.get("mana_value") is not None and "{X}" not in (card.get("mana_cost") or ""):
            spells.append((i, card))
    cost = int(leader["mana_value"])
    if not 0 < cost <= min(sum(lands.values()), 7) or total <= cost:
        return None
    dist = distinct_distribution(tuple(sorted(lands.values())), cost)
    available = total - cost
    cast = pressure = 0.
    for i, card in spells:
        hits = sum(p for k,p in enumerate(dist) if k >= card["mana_value"]) * card["quantity"]
        cast += hits
        if i in threats:
            pressure += hits
    # A second trigger on attack needs a cast no later than turn six.
    # No assumption about haste, surviving removal or connecting for damage.
    repeat = 0.
    if "enters or attacks" in leader["text"].lower() and total >= 13:
        count = sum(lands.values())
        early = sum(cards[i]["quantity"] for i,p in payments.items()
                    if cards[i]["role"] == "main" and p.ability.budget is not None
                    and p.ability.budget <= min(2,cost-1) and p.accepts(leader)
                    and "land" not in cards[i]["type_line"].lower().split(" // ")[0].split())
        spells_left = total-count
        for k in range(cost-1, min(count, 13)+1):
            ways = comb(spells_left,13-k)
            if min(k, 6) < cost:
                ways -= comb(spells_left - early, 13-k)
            repeat += comb(count,k)*ways / comb(total,13)
    return dict(landDrops=cost, names=len(lands), repeat=repeat, expectedNames=sum(k*p for k,p in enumerate(dist)),
                spell=cast/available, land=(sum(lands.values())-cost)/available, pressure=pressure/available)
