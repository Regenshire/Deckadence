"""Set checklists for Collection Helper. All lookups use the local card library."""
from contextlib import closing
import json

from db.card_finishes import printing_metadata
from db.card_treatments import has_named_back, printing_treatments, scene_printings
from db.database import get_db_connection


# A meld result is the combined back of two cards, never another copy to buy.
# Match actual back names, since a collector-number suffix alone is ambiguous.
CARD_LAYOUT = """
    c.layout NOT IN ('token','double_faced_token','emblem')
    AND NOT (c.layout='meld' AND EXISTS (
        SELECT 1 FROM chaos_cards part
        WHERE part.set_code=c.set_code AND part.layout='meld' AND part.back_face_name=c.card_name
    ))
"""
FINISHES = ("nonfoil", "foil", "etched")
QUOTE_SLOTS = {"normal": 0, "foil": 1, "etched": 2}


def set_choices():
    with closing(get_db_connection()) as db:
        return [tuple(r) for r in db.execute(f"""
            SELECT s.set_code, s.set_name, s.local_icon_svg_path
            FROM sets s WHERE EXISTS (
                SELECT 1 FROM chaos_cards c WHERE c.set_code=s.set_code AND {CARD_LAYOUT}
            )
            ORDER BY s.release_date DESC, s.set_code
        """)]


def _quotes(db, codes):
    """Read both vendors in bulk without starting a market refresh per card."""
    prices = {}
    if not any(row[1] == "quality" for row in db.execute("PRAGMA table_info(market_price_quotes)")):
        return prices
    # CROSS JOIN keeps SQLite on the small set of matching cards first, then
    # probes the price primary key instead of scanning every vendor listing.
    for provider, column in (("manapool", "card_uuid"), ("cardkingdom", "scryfall_id")):
        for uid, finish, cents in db.execute(f"""
            SELECT c.card_uuid, q.finish, q.price_cents
            FROM chaos_cards c CROSS JOIN market_price_quotes q
              ON q.printing_id=c.{column} AND q.provider=? AND q.quality='NM'
            WHERE c.set_code IN (SELECT value FROM json_each(?)) AND {CARD_LAYOUT}
        """, (provider, codes)):
            if finish in QUOTE_SLOTS:
                prices.setdefault(uid, [{}, {}, {}])[QUOTE_SLOTS[finish]][provider] = cents
    return prices


def printings(sets):
    if not isinstance(sets, list) or not sets or not all(isinstance(code, str) and code for code in sets):
        raise ValueError("Select at least one set.")
    codes = json.dumps(sorted(set(sets)))
    metadata = printing_metadata()
    cards = {}
    with closing(get_db_connection()) as db:
        quotes = _quotes(db, codes)
        scenes = scene_printings(db)
        for row in db.execute(f"""
            SELECT c.card_uuid, c.scryfall_id, c.set_code, c.collector_number, c.card_name,
                   c.rarity, c.promo_types_json, c.is_dual_faced,
                   c.layout, c.border_color, c.is_full_art, c.frame_effects_json
            FROM chaos_cards c
            WHERE c.set_code IN (SELECT value FROM json_each(?)) AND {CARD_LAYOUT}
            ORDER BY c.set_code, c.collector_number, c.card_uuid
        """, (codes,)):
            uid, sid, code, number, name, rarity, promos, dual, layout, border, full_art, effects = row
            key = (code, sid or uid)
            offers = quotes.get(uid, [{}, {}, {}])
            if key in cards:
                # Split cards may have multiple library rows for one printing.
                for slot, more in zip(cards[key]["offers"], offers):
                    slot.update(more)
                continue
            finishes, aliases = metadata.get(sid, ((), ()))
            styles, treatments = printing_treatments(scenes, uid, code, number, layout, border,
                                                      full_art, effects, promos)
            slots = [i for i, finish in enumerate(FINISHES) if finish in finishes]
            if not slots:
                # A new database can have quotes before the finish index arrives.
                slots = [i for i, offer in enumerate(offers) if offer]
                if treatments and 1 not in slots:
                    slots.append(1)
            cards[key] = dict(uid=uid, sid=sid, code=code, no=number or "", name=name,
                              alias=next((s for s in aliases if s != name), ""), rarity=rarity,
                              dual=bool(dual), frontOnly=has_named_back(layout, dual),
                              available=slots or [0], offers=offers,
                              styles=styles, treatments=treatments if 1 in slots else [])
    return list(cards.values())
