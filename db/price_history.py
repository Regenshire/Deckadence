"""Local, opt-in catalogue history. Prices are integer cents, times are UTC."""
import calendar
from collections import Counter, defaultdict
from datetime import datetime, timezone
import json
from time import time

from db.card_finishes import automatic_finish, printing_finishes

INTERVALS = ("Day", "Week", "Month", "Quarter", "Year")
FINISHES = ("normal", "foil", "etched")
PROVIDERS = ("manapool", "cardkingdom")


def ensure_schema(db):
    db.executescript("""
        CREATE TABLE IF NOT EXISTS catalogue_price_history (
            id INTEGER PRIMARY KEY, binder INTEGER NOT NULL, card_uuid TEXT NOT NULL,
            finish INTEGER NOT NULL, quality TEXT NOT NULL, provider TEXT NOT NULL,
            recorded_at REAL NOT NULL, quote_at REAL NOT NULL, cents INTEGER NOT NULL
        );
        CREATE INDEX IF NOT EXISTS catalogue_price_series ON catalogue_price_history
            (binder,card_uuid,finish,quality,provider,id DESC);
        CREATE TABLE IF NOT EXISTS catalogue_value_history (
            id INTEGER PRIMARY KEY, scope TEXT NOT NULL, binder INTEGER NOT NULL,
            code TEXT NOT NULL, provider TEXT NOT NULL, recorded_at REAL NOT NULL,
            cents INTEGER NOT NULL, quantity INTEGER NOT NULL, priced INTEGER NOT NULL,
            added INTEGER NOT NULL, removed INTEGER NOT NULL, flow INTEGER,
            reason TEXT NOT NULL, detail TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS catalogue_value_series ON catalogue_value_history
            (scope,binder,code,provider,id DESC);
        CREATE INDEX IF NOT EXISTS catalogue_history_inventory
            ON catalogue_entries(binder,card_uuid) WHERE removed=0 AND status<>1;
    """)


def next_update(stamp, interval):
    if interval in ("Day", "Week"):
        return stamp + (86400 if interval == "Day" else 604800)
    date = datetime.fromtimestamp(stamp, timezone.utc)
    months = {"Month": 1, "Quarter": 3, "Year": 12}[interval]
    year, m = divmod(date.month - 1 + months, 12)
    year += date.year
    day = min(date.day, calendar.monthrange(year, m + 1)[1])
    return date.replace(year=year, month=m + 1, day=day).timestamp()


def binders(db):
    return json.loads(db.execute("SELECT binders FROM catalogue_state WHERE singleton=1").fetchone()[0])


def _tracked(settings):
    return {i: b.get("historyInterval", "Week") for i, b in enumerate(settings)
            if b.get("priceHistory")}


def _inventory(db, tracked, ids=None):
    """Group lots of one printing/finish/grade. Binder indices are permanent IDs."""
    cards, groups = {}, defaultdict(Counter)
    if not tracked:
        return cards, groups
    finishes = printing_finishes()
    params = [json.dumps(list(tracked))]
    where = ""
    if ids is not None:
        where = "AND e.card_uuid IN (SELECT value FROM json_each(?))"
        params.append(json.dumps(list(ids)))
    seen = set()
    for entry, b, uid, finish, quality, qty, status, sid, name, code, no, surge, dest, reserved in db.execute(f"""
        SELECT e.entry_id,e.binder,e.card_uuid,e.finish,e.quality,e.quantity,e.status,c.scryfall_id,
               c.card_name,c.set_code,c.collector_number,instr(c.promo_types_json,'"surgefoil"')>0,
               r.set_code,r.quantity
        FROM catalogue_entries e
        LEFT JOIN chaos_cards c ON c.card_uuid=e.card_uuid
        LEFT JOIN catalogue_reservations r ON r.entry_id=e.entry_id AND r.set_code<>''
        WHERE e.removed=0 AND e.status<>1 AND e.binder IN (SELECT value FROM json_each(?))
              {where}
        """, params):
        key = (b, uid, finish or automatic_finish(finishes, sid, surge), quality)
        cards[key] = (sid, f"{name or 'Card'} · {code} #{no}" if code else name or "Card")
        if status != 0:
            continue
        if dest:
            groups["assigned", -1, dest][key] += reserved
        # One lot may have several set reservations.
        if entry in seen:
            continue
        seen.add(entry)
        groups["binder", b, ""][key] += qty
        groups["all", -1, ""][key] += qty
        if code:
            groups["edition", b, code][key] += qty
    groups.setdefault(("all", -1, ""), Counter())
    for b in tracked:
        groups.setdefault(("binder", b, ""), Counter())
    return cards, groups


def _quotes(db, cards, provider):
    if not cards or not db.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='market_price_quotes'").fetchone():
        return {}
    # Keep the same quality policy as PriceEngine, including a newer NM quote.
    keys = list(cards)
    wanted = [(key[1] if provider == "manapool" else cards[key][0], FINISHES[key[2]], key[3])
              for key in keys]
    rows = db.execute("""
        SELECT j.key,coalesce(s.price_cents,n.price_cents),coalesce(s.fetched_at,n.fetched_at)
        FROM json_each(?) j
        LEFT JOIN market_price_quotes n ON n.provider=? AND n.printing_id=json_extract(j.value,'$[0]')
              AND n.finish=json_extract(j.value,'$[1]') AND n.quality='NM'
        LEFT JOIN market_price_quotes s ON s.provider=? AND s.printing_id=json_extract(j.value,'$[0]')
              AND s.finish=json_extract(j.value,'$[1]') AND s.quality=json_extract(j.value,'$[2]')
              AND (n.fetched_at IS NULL OR s.fetched_at>=n.fetched_at)
        """, (json.dumps(wanted), provider, provider))
    return {keys[i]: (price, stamp) for i, price, stamp in rows if price is not None}


def _sample(db, tracked, quotes, provider, now, refresh=False):
    changed = set()
    for key, (cents, stamp) in quotes.items():
        if refresh and stamp != now:
            continue
        last = db.execute("""
            SELECT recorded_at,quote_at FROM catalogue_price_history
            WHERE binder=? AND card_uuid=? AND finish=? AND quality=? AND provider=?
            ORDER BY id DESC LIMIT 1""", (*key, provider)).fetchone()
        if last and (stamp <= last[1] or stamp < next_update(last[0], tracked[key[0]])):
            continue
        db.execute("""INSERT INTO catalogue_price_history
            (binder,card_uuid,finish,quality,provider,recorded_at,quote_at,cents)
            VALUES (?,?,?,?,?,?,?,?)""", (*key, provider, now, stamp, cents))
        changed.add(key)
    return changed


def _snapshot(db, group, provider, now, current, prior, cards, prices, reason):
    added, removed = current - prior, prior - current
    units = sum(current.values())
    known = sum(qty for key, qty in current.items() if key in prices)
    total = sum(prices[key][0] * qty for key, qty in current.items() if key in prices)
    changes = added + removed
    flow = None
    if all(k in prices for k in changes):
        flow = sum((added[k] - removed[k]) * prices[k][0] for k in changes)
    detail = cards[next(iter(changes))][1] if len(changes) == 1 else ""
    db.execute("""INSERT INTO catalogue_value_history
        (scope,binder,code,provider,recorded_at,cents,quantity,priced,added,removed,flow,reason,detail)
        VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (*group, provider, now, total, units, known, sum(added.values()), sum(removed.values()),
         flow, reason, detail))


def before_edit(db):
    settings = _tracked(binders(db))
    return settings, *_inventory(db, settings)


def after_edit(db, before, settings=None, now=None):
    """Save owned changes in the edit transaction, including moves, merges and Undo."""
    now = time() if now is None else now
    old, old_cards, prior = before
    prefs = settings if settings is not None else binders(db)
    tracked = _tracked(prefs)
    # Undo of a newly created binder can release its otherwise permanent index.
    # Its empty opening balance should not carry into a different new binder.
    if any(b >= len(prefs) for b in old):
        db.execute("DELETE FROM catalogue_value_history WHERE binder>=?", (len(prefs),))
        db.execute("DELETE FROM catalogue_price_history WHERE binder>=?", (len(prefs),))
    if not tracked:
        return
    cards, groups = _inventory(db, tracked)
    new_keys = cards.keys() - old_cards.keys()
    if not new_keys and groups == prior:
        return
    combined = {**old_cards, **cards}
    for provider in PROVIDERS:
        quotes = _quotes(db, combined, provider)
        # Only newly tracked printings need an initial sample. The price worker
        # records subsequent updates without rechecking every card on each edit.
        _sample(db, tracked, {k: quotes[k] for k in new_keys if k in quotes}, provider, now)
        for group in groups.keys() | prior.keys():
            scope, b, code = group
            if b != -1 and b not in tracked:
                continue
            current, previous = groups.get(group, Counter()), prior.get(group, Counter())
            new = b in tracked and b not in old
            coverage = b == -1 and old.keys() != tracked.keys()
            if not new and current == previous and group in prior:
                continue
            if new or coverage:
                reason = "Tracking enabled" if new or not old else "Tracked binders changed"
                previous = current
            else:
                reason = "Inventory change"
            _snapshot(db, group, provider, now, current, previous, combined, quotes, reason)


def price_update(db, provider, ids, fetched_at):
    """Called once after a provider refresh, never for a cache read or a failed request."""
    if not db.execute("SELECT 1 FROM sqlite_master WHERE name='catalogue_price_history'").fetchone():
        return
    tracked = _tracked(binders(db))
    if not tracked:
        return
    partial = ids if provider == "manapool" else None
    cards, groups = _inventory(db, tracked, partial)
    quotes = _quotes(db, cards, provider)
    sampled = _sample(db, tracked, quotes, provider, fetched_at, refresh=True)
    if not sampled:
        return
    if partial is not None:
        cards, groups = _inventory(db, tracked)
        quotes = _quotes(db, cards, provider)
    for group, current in groups.items():
        if any(k in sampled for k in current):
            _snapshot(db, group, provider, fetched_at, current, current, cards, quotes, "Price update")


def read(db, data):
    scope, provider = data.get("scope"), data.get("provider")
    b = data.get("binder", -1)
    prefs = binders(db)
    if provider not in PROVIDERS or type(b) is not int or not -1 <= b < len(prefs):
        raise ValueError("Choose a valid binder and price source.")
    if scope == "card":
        uid, finish, grade = data.get("uid"), data.get("finish"), data.get("quality", "NM")
        if b < 0 or not isinstance(uid, str) or type(finish) is not int or finish not in range(3) or not isinstance(grade, str):
            raise ValueError("Choose a card in a binder.")
        rows = db.execute("""SELECT recorded_at,cents,1,1,0,0,0,'Price update',''
            FROM catalogue_price_history
            WHERE binder=? AND card_uuid=? AND finish=? AND quality=? AND provider=? ORDER BY id""",
            (b, uid, finish, grade, provider))
    else:
        code = data.get("code", "")
        if (scope not in ("binder","all","edition","assigned") or
                (scope in ("binder","edition")) != (b >= 0) or not isinstance(code,str)
                or bool(code) != (scope in ("edition","assigned"))):
            raise ValueError("Choose a binder or set.")
        rows = db.execute("""SELECT recorded_at,cents,quantity,priced,added,removed,flow,reason,detail
            FROM catalogue_value_history WHERE scope=? AND binder=? AND code=? AND provider=? ORDER BY id""",
            (scope, b, code, provider))
    return [dict(at=round(t*1000), cents=c if priced or not n else None, qty=n, known=priced,
                 added=a, removed=r, flow=flow, reason=reason, detail=detail)
            for t,c,n,priced,a,r,flow,reason,detail in rows]
