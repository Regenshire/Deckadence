# *** CARD PRICES - Import Prices and Add Them to Packs ***
import json
import math
from contextlib import closing
import os
import zipfile
from datetime import datetime, timezone

import requests

from download_identity import get_download_user_agent

from db.database import ensure_card_price_schema, get_db_connection
from paths import ALL_PRICES_TODAY_PATH, ALL_PRICES_TODAY_ZIP_PATH
from settings import MTGJSON_ALL_PRICES_TODAY_URL


def ensure_price_download_directories():
    os.makedirs(os.path.dirname(ALL_PRICES_TODAY_PATH), exist_ok=True)


def download_all_prices_today_json():
    ensure_price_download_directories()

    headers = {
        "User-Agent": get_download_user_agent(),
        "Accept": "application/zip,application/octet-stream;q=0.9,*/*;q=0.8",
    }

    response = requests.get(
        MTGJSON_ALL_PRICES_TODAY_URL,
        headers=headers,
        timeout=300,
    )
    response.raise_for_status()

    with open(ALL_PRICES_TODAY_ZIP_PATH, "wb") as file_handle:
        file_handle.write(response.content)

    with zipfile.ZipFile(ALL_PRICES_TODAY_ZIP_PATH, "r") as zip_ref:
        zip_members = zip_ref.namelist()
        target_member = None

        for member_name in zip_members:
            if member_name.lower().endswith(".json"):
                target_member = member_name
                break

        if not target_member:
            raise ValueError("AllPricesToday zip did not contain a JSON file.")

        with zip_ref.open(target_member) as source_file:
            with open(ALL_PRICES_TODAY_PATH, "wb") as output_file:
                output_file.write(source_file.read())


PAPER_PRICE_ORDER = ("manapool", "cardkingdom", "tcgplayer")
PAPER_FINISHES = ("normal", "foil", "etched")
PAPER_PRICE_COLUMNS = tuple(
    f"{provider}_{finish}_price" for provider in PAPER_PRICE_ORDER for finish in PAPER_FINISHES
)


def _latest_usd(points):
    if not isinstance(points, dict) or not points:
        return None, None
    day = max(points)
    try:
        price = float(points[day])
    except (ValueError, TypeError, OverflowError):
        return None, None
    return (day, price) if math.isfinite(price) and price > 0 else (None, None)


def _paper_row(uuid, sources, stamp):
    paper = sources.get("paper") or {}
    prices = []
    dates = []
    for vendor in PAPER_PRICE_ORDER:
        block = paper.get(vendor) or {}
        retail = block.get("retail") or {}
        if block.get("currency", "USD") != "USD":
            retail = {}
        for finish in PAPER_FINISHES:
            day, price = _latest_usd(retail.get(finish))
            prices.append(price)
            if day:
                dates.append(day)
    return (uuid, *prices, "USD", max(dates, default=None), stamp)


def import_all_prices_today_into_database():
    """Replace the bulk snapshot atomically, independent of on-demand vendor quotes."""
    with open(ALL_PRICES_TODAY_PATH, "r", encoding="utf-8") as file_handle:
        price_data = json.load(file_handle).get("data")
    if not isinstance(price_data, dict) or not price_data:
        raise ValueError("AllPricesToday.json did not contain price data.")

    # Parse before locking SQLite. Reject an empty feed rather than losing the last good one.
    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")
    rows = [_paper_row(uid, block, stamp) for uid, block in price_data.items()]
    if not any(row[-2] for row in rows):
        raise ValueError("AllPricesToday.json contained no usable USD retail prices.")
    columns = ("card_uuid", *PAPER_PRICE_COLUMNS, "currency", "price_date", "updated_at_utc")
    placeholders = ", ".join("?" for _ in columns)
    with closing(get_db_connection()) as conn, conn:
        conn.execute("BEGIN IMMEDIATE")
        ensure_card_price_schema(conn.cursor())
        conn.execute("DELETE FROM card_prices")
        conn.executemany(
            f"INSERT INTO card_prices ({', '.join(columns)}) VALUES ({placeholders})", rows
        )
    return len(rows)


def _newer_quote(quote, row):
    """Ignore offers superseded by a later check or an updated daily snapshot."""
    fetched = quote.get("fetched_at")
    if not fetched or fetched < (quote.get("checked_at") or 0):
        return False
    day = row.get("price_date")
    if not day:
        return not quote.get("stale")
    fetched_utc = datetime.fromtimestamp(fetched, timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")
    vendor_day = (quote.get("source_updated_at") or fetched_utc)[:10]
    # MTGJSON has day precision. Break same-day ties by local acquisition time.
    return vendor_day > day or (vendor_day == day and fetched_utc > (row.get("updated_at_utc") or ""))


def lookup_paper_prices(cards):
    """Resolve USD retail per printing and finish in input order, without network calls."""
    from db.market_prices import lookup_card_prices
    if not cards:
        return []
    rows = {}
    ids = sorted({c["card_uuid"] for c in cards})
    with closing(get_db_connection()) as conn:
        for start in range(0, len(ids), 400):
            chunk = ids[start:start + 400]
            placeholders = ",".join("?" for _ in chunk)
            for row in conn.execute(
                f"SELECT * FROM card_prices WHERE currency = 'USD' AND card_uuid IN ({placeholders})",
                chunk,
            ):
                rows[row["card_uuid"]] = dict(row)

    # Reuse the market cache's printing identifiers and foil-only normalization.
    quotes = lookup_card_prices(cards, refresh=False)
    result = []
    for card, entry in zip(cards, quotes):
        row = rows.get(card["card_uuid"], {})
        finish = entry["prices"]["manapool"].get("finish") or entry["finish"]
        for vendor in PAPER_PRICE_ORDER:
            price = row.get(f"{vendor}_{finish}_price")
            quote = entry["prices"].get(vendor)
            if (quote and quote.get("finish") == finish and (quote.get("price") or 0) > 0
                    and _newer_quote(quote, row)):
                price = quote["price"]
            if price is not None and price > 0:
                result.append(dict(price=price, provider=vendor, finish=finish))
                break
        else:
            result.append(None)
    return result


def get_card_price_by_uuid(card_uuid, finish_type="normal", price_source=None):
    """Compatibility entry point returning two independent vendor quotes."""
    from db.market_prices import lookup_card_price
    return lookup_card_price(card_uuid, finish_type)


def get_pack_price_preferences(config):
    source = str(config.get("pack_price_source") or "manapool").strip().lower()
    if source not in {"manapool", "cardkingdom", "none"}:
        source = "manapool"
    enabled = source != "none" and str(config.get("display_pack_prices", "1")) == "1"
    return enabled, source


def select_price(prices, source="manapool", fallback=True):
    """Select a display quote without changing either vendor's stored data."""
    if source == "none":
        return {"price": None, "provider": None, "fallback": False}
    preferred = "cardkingdom" if source == "cardkingdom" else "manapool"
    candidates = [preferred]
    if fallback:
        candidates.append("cardkingdom" if preferred == "manapool" else "manapool")
    for provider in candidates:
        quote = (prices or {}).get(provider) or {}
        value = quote.get("price")
        if isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value):
            return {**quote, "provider": provider, "fallback": provider != preferred}
    return {"price": None, "provider": preferred, "fallback": False}


def get_finish_type_for_pack_card(card_entry):
    from db.market_prices import normalize_finish
    explicit = normalize_finish(card_entry.get("finish_type"))
    if explicit == "etched":
        return explicit
    if int(card_entry.get("sheet_is_foil") or card_entry.get("is_foil") or 0) == 1:
        return "foil"
    if "sheet_is_foil" not in card_entry and "is_foil" not in card_entry:
        return explicit
    return "normal"


def enrich_pack_cards_with_prices(cards, display_prices=True, price_source=None):
    from db.market_prices import lookup_card_prices
    from db.database import enrich_pack_card_sort_metadata
    entries = enrich_pack_card_sort_metadata(cards)
    requests = [{"card_uuid": c.get("card_uuid"), "scryfall_id": c.get("scryfall_id"),
                 "finish": get_finish_type_for_pack_card(c)} for c in entries]
    # Page rendering uses cached values only. The browser independently requests
    # missing/expired prices after cards and controls have rendered.
    prices = lookup_card_prices(requests, refresh=False) if display_prices and requests else []
    for index, entry in enumerate(entries):
        entry["finish_type"] = requests[index]["finish"]
        entry["special_badges"] = list(entry.get("special_badges") or [])
        if entry["finish_type"] == "foil" and "Foil" not in entry["special_badges"]:
            entry["special_badges"].append("Foil")
        entry["prices"] = prices[index]["prices"] if prices else {}
    return entries
