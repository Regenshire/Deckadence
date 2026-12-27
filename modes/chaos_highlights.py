"""Possible pulls by product. Never consult the selected variant or opened pack."""
import json
from contextlib import closing
import re

from db import database
from db.card_finishes import printing_finishes
from db.card_treatments import treatment_tags
from db.pricing import get_pack_price_preferences, lookup_paper_prices
from modes.chaos import is_chaos_basic_land_card, is_custom_draft_set_code


def _sheet_pool(conn, code, booster, replace_basics):
    rows = conn.execute("""
        WITH sheets AS (
          SELECT DISTINCT v.set_code, v.booster_name, slot.sheet_name
          FROM chaos_booster_variants v
          JOIN chaos_booster_variant_contents slot USING (set_code, booster_name, booster_index)
          WHERE v.set_code = ? AND v.booster_name = ? AND v.booster_weight > 0 AND slot.sheet_picks > 0
        )
        SELECT DISTINCT c.card_uuid, c.set_code AS card_set_code, c.card_name, c.type_line, c.rarity,
            c.scryfall_id, c.edhrec_rank, c.edhrec_saltiness,
            c.promo_types_json, CASE WHEN c.is_dual_faced = 1 THEN c.faces_json END AS faces_json,
            CASE WHEN lower(s.sheet_name) LIKE '%etched%' THEN 'etched'
                 WHEN s.sheet_is_foil = 1 THEN 'foil' ELSE 'normal' END AS finish
        FROM sheets
        JOIN chaos_booster_sheets s USING (set_code, booster_name, sheet_name)
        JOIN chaos_booster_sheet_cards sc USING (set_code, booster_name, sheet_name)
        JOIN chaos_cards c ON c.card_uuid = sc.card_uuid
        WHERE c.is_booster = 1 AND sc.card_weight > 0
    """, (code, booster))
    cards = [dict(row) for row in rows]
    if replace_basics:
        finishes = {card["finish"] for card in cards if is_chaos_basic_land_card(card)}
        if finishes:
            replacements = [dict(row) for row in conn.execute("""
                SELECT card_uuid, set_code AS card_set_code, card_name, type_line, rarity,
                       scryfall_id, edhrec_rank, edhrec_saltiness, promo_types_json,
                       CASE WHEN is_dual_faced = 1 THEN faces_json END AS faces_json
                FROM chaos_cards WHERE set_code = ? AND lower(rarity) = 'common' AND is_booster = 1
            """, (code,))]
            replacements = [card for card in replacements if not is_chaos_basic_land_card(card)]
            if replacements:
                cards = [card for card in cards if not is_chaos_basic_land_card(card)]
                cards.extend(dict(c, finish=f) for c in replacements for f in finishes)
    return cards


def _custom_pool(code, booster):
    pool = database.get_custom_draft_set_pack_card_pool(code)
    cards = {}
    for slot in database.get_custom_draft_pack_slots_for_booster(code, booster):
        options = database.get_custom_draft_pack_candidates_with_fallback(pool, slot)
        rule = options["effective_rule"] or slot
        finishes = {"yes": ("foil",), "common": ("normal", "foil"),
                    "low": ("normal", "foil")}.get(slot["foil_rule"], ("normal",))
        for candidate in database.filter_custom_draft_candidates_for_exact_special_category(
                options["candidates"], rule["special_category_rule"]):
            for finish in finishes:
                cards[candidate["card_uuid"], finish] = dict(candidate, finish=finish)
    return list(cards.values())


def _has_land_face(card):
    if is_chaos_basic_land_card(card) or re.search(r"\bland\b", card.get("type_line") or "", re.I):
        return True
    # Some double-faced cards only list the spell on the front in type_line.
    if not card.get("faces_json"):
        return False
    try:
        faces = json.loads(card["faces_json"])
    except (ValueError, TypeError):
        return False
    return isinstance(faces, list) and any(
        isinstance(face, dict) and re.search(r"\bland\b", face.get("type_line") or "", re.I)
        for face in faces
    )


def _foil_effect(card, finish):
    if finish == "normal":
        return None
    if finish == "foil" and "surgefoil" in treatment_tags(card.get("promo_types_json")):
        return "surge"
    return "foil"


def _best_value(cards):
    best = None
    for card, quote in zip(cards, lookup_paper_prices(cards)):
        if quote is None or (best and quote["price"] <= best["price"]):
            continue
        best = dict(kind="value", name=card["card_name"], uuid=card["card_uuid"],
                    price=quote["price"], source=quote["provider"], finish=quote["finish"],
                    foilEffect=_foil_effect(card, quote["finish"]))
    return best


def _low_rarity_score(card):
    saltiness = card.get("edhrec_saltiness") or 0
    return card["edhrec_rank"] * (100 - saltiness * 10) / 100


def _best_low_rarity(cards, excluded_names, rarity=None):
    rarities = (rarity,) if rarity else ("common", "uncommon")
    eligible = [
        c for c in cards
        if (c["rarity"] or "").lower() in rarities
        and (c["edhrec_rank"] or 0) > 0
        and c["card_name"].casefold() not in excluded_names
        and not _has_land_face(c)
    ]
    if not eligible:
        return None
    best = min(eligible, key=_low_rarity_score)
    # Prefer regular art for the low-rarity pick if the same printing has both finishes.
    finish = best["finish"]
    if any(c["card_uuid"] == best["card_uuid"] and c["finish"] == "normal" for c in eligible):
        only = printing_finishes().get(best.get("scryfall_id"))
        finish = only if only in ("foil", "etched") else "normal"
    return dict(kind="low", name=best["card_name"], uuid=best["card_uuid"],
                rarity=best["rarity"], foilEffect=_foil_effect(best, finish), rank=best["edhrec_rank"])


def pack_highlights(code, booster, config):
    custom = is_custom_draft_set_code(code)
    if custom:
        cards = _custom_pool(code, booster)
    else:
        with closing(database.get_db_connection()) as conn:
            cards = _sheet_pool(conn, code, booster, config.get("chaos_replace_basic_lands") == "1")
    if not cards:
        return []
    cards.sort(key=lambda c: (c["card_name"], c["card_uuid"], c["finish"]))
    value = _best_value(cards) if get_pack_price_preferences(config)[0] else None
    picks = [value] if value else []
    mode = config.get("chaos_pack_meta_second_slot", "both")
    if mode == "none":
        return picks
    # Bonus sheets can win Most Valuable, but low-rarity picks must be from
    # the pack's own set. A custom set defines its own membership across sets.
    if not custom:
        cards = [card for card in cards if card["card_set_code"] == code]
    # Return the stack back to front. A single slot ranks both rarities together.
    rarities = (None,) if mode == "single" else ("uncommon", "common")
    for rarity in rarities:
        excluded = {pick["name"].casefold() for pick in picks}
        low = _best_low_rarity(cards, excluded, rarity)
        if low:
            picks.append(low)
    return picks
