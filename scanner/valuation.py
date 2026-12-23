"""Optional local price evidence for otherwise indistinguishable older printings."""
from dataclasses import dataclass
from datetime import date
from math import isfinite
import json
import sqlite3


@dataclass(frozen=True, slots=True)
class Quote:
    appearance: tuple
    date: str
    currency: str
    amount: float


def load_quotes(db):
    """Take one read-only snapshot during index construction, never during capture."""
    # Limit the extra metadata to ordinary older printings with a List counterpart.
    # Keep the printed identity separate from the catalogue UUID and market price.
    quotes = {}
    try:
        rows = db.execute("""
            SELECT c.card_uuid, c.frame_version, c.border_color, c.scryfall_illustration_id,
                   c.rarity, c.frame_effects_json, s.oracle_id, s.lang, s.games,
                   p.price_date, p.currency, p.tcgplayer_normal_price
              FROM chaos_cards c
              JOIN scryfall_default_cards s ON s.scryfall_id=c.scryfall_id
              JOIN card_prices p ON p.card_uuid=c.card_uuid
             WHERE c.frame_version IN ('1993','1997','2003') AND c.layout='normal'
               AND c.is_full_art=0 AND c.is_textless=0 AND c.promo_types_json='[]'
               AND c.security_stamp='' AND c.card_name IN (
                   SELECT card_name FROM chaos_cards WHERE set_code='PLST'
               )
        """)
        for uid, frame, border, art, rarity, effects, oracle, lang, games, day, currency, amount in rows:
            if not (border and art and rarity and oracle and lang and currency and day):
                continue
            try:
                modes = json.loads(games)
                treatment = json.loads(effects)
                if (not isinstance(modes, list) or "paper" not in modes or
                        not isinstance(treatment, list) or not all(isinstance(t, str) for t in treatment)
                        or date.fromisoformat(day).isoformat() != day):
                    continue
                amount = float(amount)
            except (ValueError, TypeError, OverflowError):
                continue
            if not isfinite(amount) or amount <= 0:
                continue
            key = (oracle, art, frame, border, rarity, lang, tuple(sorted(treatment)))
            quotes[uid] = Quote(key, day, currency, amount)
    except sqlite3.Error:
        # An older database or an unavailable pricing table disables only this hint.
        return {}
    return quotes


def original_and_reprint(result):
    """Only two complete, equally supported candidates sharing the same printed footer."""
    items = result["candidates"]
    if (result["status"] != "review" or result["reason"] != "ambiguous_printing" or
            result["candidate_count"] != 2 or len(items) != 2):
        return None
    for row in items:
        fields = set(row["matches"])
        if (row["conflicts"] or row["uncertain"] or row["is_token"] or row["layout"] != "normal" or
                not {"year_and_size", "name"} <= fields or not {"number", "padded_number"} & fields):
            return None
    base, reprint = sorted(items, key=lambda row: row["set_code"] == "PLST")
    expected = base["set_code"] + "-" + base["collector_number"]
    if (base["set_code"] == "PLST" or reprint["set_code"] != "PLST" or
            reprint["collector_number"] != expected or base["name"] != reprint["name"]):
        return None
    return base, reprint


def lower_value_default(result, quotes):
    """Return a reversible suggestion. A normal price is never a finish decision."""
    pair = original_and_reprint(result)
    footer = result["footer"]
    if (not pair or not result.get("verified_legacy_pair") or result.get("list_mark") is not None
            or result.get("silver_stamp") or result.get("stamp_year") or footer.get("conflicting_fields")
            or footer.get("premium_marker") or result["finish"].get("separator") == "star"
            or result["finish"]["status"] == "review" or result["finish"].get("finish") not in (None, "nonfoil")
            or any("nonfoil" not in item["finishes"] for item in pair)):
        return result
    first, second = (quotes.get(row["card_uuid"]) for row in pair)
    if (not first or not second or first.appearance != second.appearance or
            first.date != second.date or first.currency != second.currency or first.amount == second.amount):
        return result
    preferred = pair if first.amount < second.amount else pair[::-1]
    basis = dict(source="TCGplayer", currency=first.currency, date=first.date, price_basis="nonfoil",
                 prices={row["card_uuid"]: quotes[row["card_uuid"]].amount for row in pair})
    return dict(result, status="provisional", reason="lower_value_printing", candidates=list(preferred),
                price_comparison=basis)
