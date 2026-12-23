"""Non-persistent what-if scoring for the two Deck Analysis entry points."""
from . import analysis, diagnostics, local_scoring


def find_cards(db, query):
    """One legal paper printing per name. Only the local catalog is consulted."""
    if not isinstance(query, str) or not 2 <= len(query.strip()) <= 120:
        raise ValueError("Enter at least two characters from a card name.")
    term = query.strip().replace("’", "'")
    rows = db.execute("""
        WITH choices AS (
          SELECT oracle_id,card_name,mana_value,type_line,color_identity_json
          FROM card_gameplay
          WHERE has_paper_printing=1 AND commander_legality='legal'
            AND instr(lower(card_name),lower(?)) > 0
          ORDER BY card_name = ? COLLATE NOCASE DESC, instr(lower(card_name),lower(?)),card_name
          LIMIT 18
        )
        SELECT choices.*, (SELECT c.card_uuid FROM card_gameplay_printings p
            JOIN chaos_cards c ON c.scryfall_id=p.scryfall_id COLLATE NOCASE
            WHERE p.oracle_id=choices.oracle_id ORDER BY c.card_uuid LIMIT 1) AS uuid
        FROM choices""", (term,term,term))
    return [dict(uuid=r["uuid"], name=r["card_name"], oracleId=r["oracle_id"],
                 identity=analysis._json_list(r["color_identity_json"]),
                 type=r["type_line"], mana=r["mana_value"]) for r in rows if r["uuid"]]


def commander_choices(cards):
    """Return legal exchanges between the command zone and the same library."""
    options = {}
    for zone, original in enumerate(cards):
        if original["role"] not in ("commander","partner"):
            continue
        legal = []
        for index, other in enumerate(cards):
            if (other["role"] != "main" or other["quantity"] != 1 or
                    not diagnostics._eligible(other)):
                continue
            trial = list(cards)
            trial[zone] = dict(original, role="main")
            trial[index] = dict(other, role=original["role"])
            if not diagnostics.construction(trial):
                legal.append(index)
        if legal:
            options[str(zone)] = legal
    return options


def _entries(cards):
    if not isinstance(cards,list) or not 1 <= len(cards) <= 100:
        raise ValueError("Reopen a complete Commander deck before testing changes.")
    expanded=[]
    for row in cards:
        if not isinstance(row,dict):
            raise ValueError("Invalid card.")
        qty,role,uid=row.get("quantity"),row.get("role"),row.get("printing")
        if (role not in ("commander","main","partner") or not isinstance(uid,str)
                or not 1 <= len(uid) <= 128 or type(qty) is not int or not 1 <= qty <= 100):
            raise ValueError("A card is missing a printing or a valid quantity.")
        expanded.extend(dict(cardUuid=uid, role=role, filtered=False) for _ in range(qty))
        if len(expanded)>100:
            raise ValueError("The deck must contain exactly 100 cards.")
    if len(expanded)!=100:
        raise ValueError("The deck must contain exactly 100 cards.")
    return expanded


def _summarize(snapshot, score, selected):
    card=snapshot["cards"][selected]
    oid=card["oracleId"]
    context=score["rankContext"]
    shared=context.get("shared")
    engines=[c["card_name"] for c in snapshot["cards"] if shared and c["oracleId"] in shared["engines"]]
    action=score["responses"].get(oid)
    if action:
        face=(card.get("faces_json") or [card])[action["face"]]
        action=dict(action, name=face.get("face_name") or card["card_name"],
                    abilities=oid in score["evidence"].get("abilityCounter", ()))
    return dict(manaRating=(score.get('manaBase') or {}).get('rating'),
                gameChangerDelta=(score.get("gameChangerBonus") or {}).get("delta",0),
                competitiveDelta=(score.get("competitive") or {}).get("delta",0),
                basePower=score.get("basePower",score["power"]),
                shared=shared, engines=engines, response=action, ramp=score["rampSources"].get(oid),
                removal=score.get("removalActions",{}).get(oid), damage=score.get("damageRoutes",{}).get(oid),
                payoff=score["payoffEffects"].get(oid), payoffAccess=score["payoffAccess"],
                conditionalFace=score["conditionalFaces"].get(oid), sagaEngine=score["sagaEngines"].get(oid),
                engine=score["engines"].get(oid), tokenBatches=score["tokenBatches"].get(oid),
                **{name:score[name] for name in
                   ("power","bracket","resilience","restrictions","effectiveSupport",*local_scoring.WEIGHTS)},
                name=card["card_name"], commander=snapshot["commander"],
                matches=score["commanderSupport"].get(oid,{}).get("reasons",[]),
                weight=score["roleWeights"].get(oid), land="Land" in card["type_line"].split(" // ")[0])


def compare(db, deck_id, body):
    """Rebuild both sides from local Oracle facts, including all combo restrictions."""
    rows=body.get("cards")
    entries=_entries(rows)
    pos=body.get("remove")
    if type(pos) is not int or not 0 <= pos < len(rows):
        raise ValueError("Select a card to replace.")
    before=analysis.snapshot(db,deck_id,dict(entries=entries,format="Commander",sideboard=[]))
    if not before:
        raise ValueError("This deck is no longer available.")
    if (len(before["cards"])!=len(rows) or
            any(c["printing"]!=r["printing"] or c["role"]!=r["role"] or c["quantity"]!=r["quantity"]
                for c,r in zip(before["cards"],rows))):
        raise ValueError("The card data changed. Reopen the deck and try again.")
    current=local_scoring.evaluate(before)
    if not current:
        raise ValueError("The current cards could not be scored. Check Deck data.")
    change=rows[pos]
    slot=sum(r["quantity"] for r in rows[:pos])
    role=change["role"]
    if role=="main":
        uid=body.get("add")
        if not isinstance(uid,str) or not 1 <= len(uid) <= 128 or uid==change["printing"]:
            raise ValueError("Choose a different card.")
        entries[slot]=dict(cardUuid=uid,role=role,filtered=False)
    else:
        to=body.get("promote")
        if type(to) is not int or to not in commander_choices(before["cards"]).get(str(pos),[]):
            raise ValueError("Choose an eligible commander from your deck.")
        other=sum(r["quantity"] for r in rows[:to])
        uid=entries[other]["cardUuid"]
        entries[slot]["role"]="main"
        entries[other]["role"]=role
    after=analysis.snapshot(db,deck_id,dict(entries=entries,format="Commander",sideboard=[]))
    if not after:
        raise ValueError("The list changed. Reopen the deck and try again.")
    added=next((i for i,c in enumerate(after["cards"]) if c["printing"]==uid and c["role"]==role),None)
    if added is None:
        raise ValueError("No local printing was found for this card.")
    if after["cards"][added].get("oracleId")==before["cards"][pos].get("oracleId"):
        raise ValueError("Both printings represent the same card.")
    if after["construction"]:
        issue=after["construction"][0]
        raise ValueError(issue["title"]+". "+issue["note"])
    new=local_scoring.evaluate(after)
    if not new:
        raise ValueError("The proposed list is missing scoring data. Try a different card.")
    return dict(before=_summarize(before,current,pos),after=_summarize(after,new,added))
