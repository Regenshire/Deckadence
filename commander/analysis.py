"""Read-only snapshots for the two Deck Analysis entry points."""
from collections import Counter
import json
import math

from db import analysis_catalog
from . import brackets, diagnostics, guidance, library, win_requirements


def _json_list(value):
    try:
        data = json.loads(value or "[]")
    except (ValueError, TypeError):
        return []
    return data if isinstance(data, list) else []


def _builder_cards(entries):
    # Builder expands each saved quantity into one element per physical copy.
    if not isinstance(entries, list) or len(entries) > 10000:
        raise ValueError("Invalid Deck Builder card list.")
    for entry in entries:
        if not isinstance(entry, dict):
            raise ValueError("Invalid Deck Builder card.")
        uuid = entry.get("cardUuid") or ""
        name = entry.get("cardName") or ""
        role = entry.get("role", "main")
        if (not isinstance(uuid, str) or len(uuid) > 128 or
                not isinstance(name, str) or len(name) > 512 or
                role not in ("main", "commander", "partner")):
            raise ValueError("Invalid Deck Builder card.")
        yield uuid, name, role, entry.get("filtered") is not False, 1


def _metadata(db, ids):
    """Match printings only. Names can be ambiguous and custom artwork can reuse a UUID."""
    cards = {}
    faces = {}
    for start in range(0, len(ids), 400):
        batch = ids[start:start + 400]
        placeholders = ",".join("?" for _ in batch)
        # Keep the IN predicate on the view. An outer join here makes SQLite
        # materialize all printings before filtering to the requested deck.
        for row in db.execute(f"""
            SELECT g.card_uuid,cc.edhrec_rank,
                g.oracle_id,g.card_name,g.layout,g.type_line,g.mana_cost,g.mana_value,g.power,g.toughness,g.loyalty,
                g.colors_json,g.color_identity_json,g.produced_mana_json,g.oracle_text,
                g.game_changer_category,g.keywords_json,g.commander_legality,g.has_paper_printing
            FROM card_gameplay_by_printing g JOIN chaos_cards cc USING(card_uuid)
            WHERE g.card_uuid IN ({placeholders})""", batch):
            cards[row["card_uuid"]] = row
        # Preserve the Builder's original detailed charts even before the
        # optional gameplay catalog has been populated. Do not use the printing
        # fields to infer Oracle text, roles, or Game Changer status.
        missing = [uuid for uuid in batch if uuid not in cards]
        if missing:
            placeholders = ",".join("?" for _ in missing)
            for row in db.execute(f"""
                SELECT c.card_uuid, NULL AS oracle_id, x.card_uuid IS NOT NULL AS custom,
                       c.type_line,c.mana_cost,c.mana_value,c.color_identity_json,
                       c.layout,c.edhrec_rank,c.faces_json
                FROM chaos_cards c LEFT JOIN custom_cards x ON c.card_uuid=x.card_uuid
                WHERE c.card_uuid IN ({placeholders})""", missing):
                cards[row["card_uuid"]] = row
    multi = list({c["oracle_id"] for c in cards.values()
                  if c["oracle_id"] and c["layout"] != "normal"})
    for start in range(0, len(multi), 400):
        batch = multi[start:start + 400]
        placeholders = ",".join("?" for _ in batch)
        for face in db.execute(f"""
            SELECT oracle_id,face_index,face_name,type_line,mana_cost,mana_value,oracle_text,power,toughness
            FROM card_gameplay_faces WHERE oracle_id IN ({placeholders})
            ORDER BY oracle_id,face_index""", batch):
            faces.setdefault(face["oracle_id"], []).append(dict(face))
    return cards, faces


def _card(uuid, name, role, filtered, quantity, cards, faces):
    row = cards.get(uuid)
    result = dict(card_name=name or "Unknown card", printing=uuid if uuid in cards else "",
                  role=role, filtered=filtered, quantity=quantity)
    if not row or not row["oracle_id"]:
        if row and not row["custom"] and row["type_line"]:
            result["chart"] = {k: row[k] for k in ("type_line", "mana_cost", "mana_value",
                               "color_identity_json", "layout", "edhrec_rank", "faces_json")}
        return dict(result, unknown=True, custom=bool(row and row["custom"]), printingMissing=uuid not in cards)
    parts = faces.get(row["oracle_id"], [])
    rules = row["oracle_text"] or "\n\n".join(
        f"{f['face_name']}\n{f['oracle_text'] or ''}" for f in parts if f["oracle_text"])
    result.update(card_name=row["card_name"], oracleId=row["oracle_id"],
                  layout=row["layout"], faces_json=parts, type_line=row["type_line"],
                  mana_value=row["mana_value"], mana_cost=row["mana_cost"] or "",
                  power=row["power"], toughness=row["toughness"], loyalty=row["loyalty"],
                  colors=_json_list(row["colors_json"]),
                  color_identity_json=_json_list(row["color_identity_json"]),
                  produces=_json_list(row["produced_mana_json"]),
                  keywords=_json_list(row["keywords_json"]), text=rules,
                  category=row["game_changer_category"], edhrec_rank=row["edhrec_rank"],
                  legality=row["commander_legality"], paper=bool(row["has_paper_printing"]))
    if name and name != row["card_name"]:
        result["printedName"] = name
    return result


def _reports(report, allow_scrycheck):
    results = {}
    for key, source in report["reports"].items():
        if key not in library.PROVIDERS or (key == "scrycheck" and not allow_scrycheck):
            continue
        scores = source.get("scores", {})
        power = scores.get("power")
        if not scores.get("checked") or not isinstance(power, (float, int)) or not math.isfinite(power):
            continue
        results[key] = {**scores, "deckUrl": library.analysis_url(
            {"provider": key, "scores": scores})}
    return results


def snapshot(db, deck_id, payload, *, allow_scrycheck=False, upgrades=False):
    deck = db.execute("""SELECT deck_name,deck_format FROM decks
                         WHERE deck_id=? AND status='active'""", (deck_id,)).fetchone()
    if deck is None:
        return None
    saved = [(r["card_uuid"] or "", r["card_name"], r["deck_role"] or "main", True, r["quantity"])
             for r in db.execute("""SELECT card_uuid,card_name,deck_role,quantity FROM deck_cards
                                    WHERE deck_id=? AND deck_zone='deck' AND quantity>0
                                    ORDER BY deck_card_id""", (deck_id,))]
    rows = list(_builder_cards(payload["entries"])) if "entries" in payload else saved
    commander = payload.get("format", deck["deck_format"]) == "Commander"
    grouped = Counter()
    for uuid, name, role, filtered, count in rows:
        grouped[uuid, name, role if commander else "main", filtered] += count
    # Imported companions share a storage zone with the sideboard. Identify
    # possible companions by ability, never merge them into the playable list.
    side = []
    if commander:
        if "entries" in payload:
            side = list(_builder_cards(payload.get("sideboard", [])))
        else:
            side = [(r[0],r[1],"main",True,r[2]) for r in db.execute(
                "SELECT card_uuid,card_name,quantity FROM deck_cards WHERE deck_id=? AND deck_zone='sideboard' AND quantity>0",
                (deck_id,))]
    metadata, faces = _metadata(db, list({key[0] for key in grouped if key[0]} | {r[0] for r in side if r[0]}))
    cards = [_card(*key, qty, metadata, faces) for key, qty in grouped.items()]
    cards.sort(key=lambda c: {"commander": 0, "partner": 1}.get(c["role"], 2))
    leaders = [c for c in cards if c["role"] in ("commander", "partner")]
    identity = {k for c in leaders or cards for k in c.get("color_identity_json", [])}
    identity_known = bool(cards) and all("color_identity_json" in c for c in leaders or cards)

    def contents(entries):
        counts = Counter()
        for uuid, name, role, _, qty in entries:
            counts[uuid, name, role] += qty
        return counts

    edited = contents(rows) != contents(saved) or commander != (deck["deck_format"] == "Commander")
    result = dict(name=deck["deck_name"], isCommander=commander, edited=edited, cards=cards,
                  type="", plan="", providers={}, bracketOverride=None, art="",
                  commander=" & ".join(c["card_name"] for c in leaders),
                  identity="".join(k for k in "WUBRG" if k in identity) or ("C" if identity_known else ""))
    if upgrades:
        result["side"] = [_card(*row, metadata, faces) for row in side]
        return result
    # A fresh installation can open Builder before the optional report module.
    if commander and db.execute("SELECT 1 FROM pragma_table_info('deck_commander_reports') "
                                "WHERE name='bracket_override'").fetchone():
        report = library.deck_data(db, deck_id, persist=False)
        if report:
            result.update(type=report["type"], plan=report["plan"], bracketOverride=report["bracketOverride"])
            if not edited:
                result.update(providers=_reports(report, allow_scrycheck), art=report["art"])
    analysis_catalog.enrich(result)
    # Missing pieces stay outside the deck and all calculations. Fetch their
    # rules in one bounded query without loading unrelated printing images.
    absent = {oid for v in result.get("combos", {}).get("missing", ()) for oid in v["missing"]}
    if absent:
        marks = ",".join("?" for _ in absent)
        previews = {oid: dict(mana_cost=cost, type_line=line, text=text, faces_json=[])
                    for oid,cost,line,text in db.execute(
                        f"SELECT oracle_id,mana_cost,type_line,oracle_text FROM card_gameplay WHERE oracle_id IN ({marks})",
                        tuple(absent))}
        for face in db.execute(f"""SELECT oracle_id,face_name,type_line,mana_cost,oracle_text
                                  FROM card_gameplay_faces WHERE oracle_id IN ({marks}) ORDER BY face_index""", tuple(absent)):
            if face["oracle_id"] in previews:
                previews[face["oracle_id"]]["faces_json"].append(dict(face))
        result["comboCards"] = previews
    if commander:
        observed = dict(db.execute("SELECT oracle_id,category FROM card_game_changers"))
        result["guidance"] = brackets.compare(cards, observed, guidance.status())
        result["construction"] = diagnostics.construction(cards)
        result["patterns"] = diagnostics.patterns(cards)
        result["winRequirements"] = win_requirements.assess(cards, result.get("combos"))
        result["companions"] = []
        companions = set()
        for uuid, name, *_ in side:
            c = _card(uuid, name, "main", True, 1, metadata, faces)
            if "Companion" in c.get("keywords", []) and c["oracleId"] not in companions:
                companions.add(c["oracleId"])
                c["notes"] = diagnostics.companion_notes(c, leaders, cards)
                result["companions"].append(c)
    return result
