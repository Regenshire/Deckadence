"""Small, bounded land advantages beyond the on-curve payment percentage.

Use the two leaders' combined color identity and colors in actual costs. A
premium land's name, market price, and other providers are never inputs.
"""
from math import comb, expm1, fsum
import re

from . import board_mana, brackets, mana_lands as ml, resource_roles


FAST = "Permanent fast mana"
DUAL = "Original dual"
FETCH = "Fetch land"
SHOCK = "Shock land"
TRIOME = "Triome"
TRIPLE = "Three-color land"
WEIGHT = {FAST:1., DUAL:.80, FETCH:.65, SHOCK:.65, TRIOME:.40, TRIPLE:.30}
LANDFALL = re.compile(r"\bwhenever (?:a|another) land (?:enters(?: the battlefield)? under your control|you control enters(?: the battlefield)?),")


def _access(cards, size, predicate):
    """At least one other relevant slot in the first ten, given the land."""
    hits = 0
    for c in cards:
        if not predicate(c):
            continue
        if c["role"] in ("commander", "partner"):
            return 1.
        if c["role"]=="main":
            hits += c["quantity"]
    if not hits:
        return 0.
    return 1-comb(max(0,size-1-hits),9)/comb(size-1,9)


def _acceleration(c, land, cards, size, prices, support):
    if land.pregame:
        return (7/10)*(3/4), "Opening seven, going later and exiling another card."
    if land.creature_output or land.enchantment_output:
        role = board_mana.CREATURES if land.creature_output else board_mana.ENCHANTMENTS
        body = "creatures" if land.creature_output else "enchantments"
        chance = support.get((role,2),0.)
        three = support.get((role,3),0.)
        four = support.get((role,4),0.)
        return chance, (f"With this land available by turn five, at least two {body} in {chance:.1%} "
                        f"of starts, at least three in {three:.1%} and at least four in {four:.1%}.")
    if land.amount>1:
        def useful(card):
            # Need two units the same tap can pay. A colored pip cannot
            # use colorless mana, and a Workshop cannot cast a nonartifact.
            if land.restrict and not land.accepts((card.get("type_line") or "").split(" // ")[0].lower()):
                return False
            price = prices.get(card["oracleId"])
            return bool(price and price[0]-sum(not p & ml.mask("C") for p in price[1])>=2)
        note = ("Three colorless mana for artifact spells only." if land.restrict
                else "Two colorless mana at the cost of 2 damage.")
        return _access(cards,size,useful), note
    return 0., "No supported acceleration."


def _engine(cards, size, fetch, pool, eligible):
    """Given this fetch, count a compatible effect and targets still in the deck.

    In the other nine slots a trigger needs one remaining target. Reusing
    the same fetch needs two. A card with both effects counts once.
    """
    total=size-1
    if total<9 or not eligible:
        return 0.
    routes=[]
    for c in cards:
        key=c["oracleId"]
        if key==fetch or c["role"] not in ("main","commander","partner"):
            continue
        face=(c.get("faces_json") or [c])[0]
        text=resource_roles.rules(face.get("oracle_text") or face.get("text") or "")
        if LANDFALL.search(text) and 'lands with different names' not in text:
            need=1
        elif eligible>=2 and resource_roles.fetch_reuse(text):
            need=2
        else:
            continue
        leader=c["role"]!="main"
        target=pool.get(key)
        matches=bool(target and ml.targets((target,),pool[fetch].search))
        routes.append((need,leader,matches,c["quantity"]))
    if not routes:
        return 0.
    wins=0
    for drawn in range(min(eligible-1,9)+1):
        others=9-drawn
        usable=[r for r in routes if r[0]<=eligible-drawn]
        if not usable:
            continue
        ways=comb(eligible,drawn)*comb(total-eligible,others)
        if not any(r[1] for r in usable):
            inside=sum(q for _,_,match,q in usable if match)
            outside=sum(q for _,_,match,q in usable if not match)
            ways-=comb(eligible-inside,drawn)*comb(total-eligible-outside,others)
        wins+=ways
    return wins/comb(total,9)


def evaluate(cards, size, sources, lands, tests, paid, early, support):
    identities = {x for c in cards if c["role"] in ("commander","partner")
                  for x in (c.get("color_identity_json") or ()) if x in "WUBRG"}
    prices = {c["oracleId"]:price for c,price,*_ in tests}
    demand = {color for price in prices.values() for pip in price[1]
              for color in "WUBRG" if pip & ml.mask(color)}
    if identities:
        demand &= identities
    needed = ml.mask(demand)
    scale = len(demand)/5 if len(demand)>1 else 0.
    items = {}
    search_misses = 0
    for c in cards:
        oid = c["oracleId"]
        land = lands.get(oid)
        if not land or land.back_face or land.fixed_choice or c["role"]!="main":
            continue
        text = (c.get("text") or "").lower()
        types = set(land.types).intersection(ml.BASIC)
        used = (land.mana & needed).bit_count()
        factor = scale
        if brackets.GAME_CHANGERS.get(oid,(None,None))[1]=="fastmana":
            kind = FAST
            factor,note = _acceleration(c, land, cards, size, prices, support)
        elif land.search:
            matches = ml.targets(sources,land.search)
            if not matches and "Land search" in (c.get("roleTags") or {}):
                search_misses += c["quantity"]
            if not (len(land.search)==2 and "basic" not in land.search and
                    land.entry=="open" and not land.fetched_tapped and
                    "{t}, pay 1 life, sacrifice " in text):
                continue
            kind = FETCH
            colors = 0
            ready = 0
            for i in matches:
                target = sources[i]
                colors |= target.mana & needed
                if target.entry=="open" and not target.creature:
                    ready |= target.mana & needed
            # Two useful colors earn the normal fixing value. A tapped-only
            # choice is less useful. The curve solver handles target depletion.
            usable = colors.bit_count()
            factor *= min(1,(usable+ready.bit_count())/4) if usable>=2 else 0.
            note = f"{len(matches)} eligible cards. {usable} needed colors, {ready.bit_count()} available untapped."
            if matches and scale and usable:
                engine = _engine(cards,size,oid,lands,len(matches))
                if engine:
                    # A second land entry or a replay is possible, never
                    # assumed to draw a card or to be a second land drop.
                    factor += .20*engine*scale
                    note += (f" With this fetch in the first ten cards, {engine:.1%} of samples have a land "
                             "trigger or replay effect and enough targets left. Replay needs two targets.")
        elif len(types)==2 and land.entry=="open" and used>=2:
            if land.life==2:
                kind,note = SHOCK,"Two searchable types. Untapped for 2 life."
            elif not re.sub(r"\([^()]*\)","",text).strip():
                kind,note = DUAL,"Two searchable types. Untapped with no life payment."
            else:
                continue
        elif land.entry=="tapped" and used==3 and (land.mana & ml.mask("WUBRG")).bit_count()==3:
            if len(types)==3:
                kind,note = TRIOME,"Three searchable types. Enters tapped."
            elif re.search(r"\{t\}: add \{[wubrg]\}, \{[wubrg]\}, or \{[wubrg]\}\.",text):
                kind,note = TRIPLE,"Three colors. Enters tapped and lacks the basic land types."
            else:
                continue
        else:
            continue
        if not scale and kind!=FAST:
            continue
        units = WEIGHT[kind]*factor*c["quantity"]
        items[oid] = dict(kind=kind, units=round(units,6), note=note)
        if land.creature_output or land.enchantment_output:
            items[oid]["online"] = round(factor,6)
            role = board_mana.CREATURES if land.creature_output else board_mana.ENCHANTMENTS
            items[oid]["three"] = round(support.get((role,3),0.),6)
            items[oid]["four"] = round(support.get((role,4),0.),6)
    # A ten-card sample gives diminishing returns. The bonus cannot
    # replace missed colors, exceed one point or raise the rating past 10.
    # Keep fixing saturation independent of acceleration. For acceleration
    # average the chance to have useful support with actual early payments.
    # A payment opportunity never counts twice, even with multiple fast lands.
    fixing = fsum(x["units"] for x in items.values() if x["kind"]!=FAST)
    fast = fsum(x["units"] for x in items.values() if x["kind"]==FAST)
    fix_credit = -.65 * expm1(-10*fixing/(size*.65))
    burst = .5*(10*fast/size + 10*early) if fast else 0.
    fast_credit = -.35 * expm1(-burst/.35)
    bonus = min(10*(1-paid), paid*(fix_credit+fast_credit))
    return dict(colors="".join(k for k in "WUBRG" if k in demand),
                scale=scale, base=round(10*paid,2), bonus=round(bonus,6),
                cards=items, deadSearches=search_misses)
