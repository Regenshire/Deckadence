"""Deck Analysis upgrade previews and transactional operations on a selection."""
from collections import OrderedDict, Counter
from contextlib import closing
from datetime import date
import json
from secrets import token_urlsafe
from threading import Lock

from db import print_packages
from db.card_finishes import automatic_finish, printing_finishes
from db.deckdb import deck_utc_now
from . import analysis, brackets, library, upgrade_model


def _available(db):
    if not db.execute("SELECT 1 FROM sqlite_master WHERE name='catalogue_state'").fetchone():
        return {}
    state = db.execute("SELECT binders FROM catalogue_state").fetchone()
    binders = json.loads(state[0]) if state else []

    def folder(i):
        parts, seen = [], set()
        while i != -1:
            if i in seen or not 0 <= i < len(binders) or not binders[i].get("includeInUpgrades", True):
                return None
            seen.add(i)
            parts.append(binders[i]["name"])
            i = binders[i].get("parent", -1)
        return dict(folder=parts[0] if parts else "Unsorted", path=" / ".join(reversed(parts)) or "Unsorted")

    lots = {}
    for uid, status, finish, binder, free in db.execute("""
            SELECT e.card_uuid,e.status,e.finish,e.binder,
                   e.quantity-COALESCE(a.qty,0)-COALESCE(r.qty,0) AS free
            FROM catalogue_entries e
            LEFT JOIN (SELECT entry_id,SUM(quantity) qty FROM catalogue_assignments GROUP BY entry_id) a USING(entry_id)
            LEFT JOIN (SELECT entry_id,SUM(quantity) qty FROM catalogue_reservations GROUP BY entry_id) r USING(entry_id)
            WHERE e.removed=0 AND e.status IN (0,1) AND free>0
            ORDER BY e.status, free DESC,e.position"""):
        location = folder(binder)
        if location and uid not in lots:
            lots[uid] = dict(**location, count=free, finish=finish, status="Proxy" if status else "Owned")
    return lots


def _cards(db, pairs, stock):
    ids = list({p[k] for p in pairs for k in ("add", "out") if p[k]})
    if not ids:
        return {}
    meta, faces = analysis._metadata(db, ids)
    finishes = printing_finishes()
    result = {}
    marks = ",".join("?" for _ in ids)
    for uid, code, num, sid, promo in db.execute(f"""
            SELECT card_uuid,set_code,collector_number,scryfall_id,promo_types_json
            FROM chaos_cards WHERE card_uuid IN ({marks})""", ids):
        c = analysis._card(uid, "", "main", True, 1, meta, faces)
        lot = stock.get(uid, {})
        finish = lot.get("finish") or automatic_finish(finishes, sid, "surgefoil" in (promo or ""))
        result[uid] = dict(printing=uid, card_name=c["card_name"], mana_cost=c["mana_cost"],
                           type_line=c["type_line"], mana_value=c["mana_value"], code=code, num=num,
                           category=brackets.GAME_CHANGERS.get(c["oracleId"], (False, None))[1],
                           stock=lot, finish=finish)
    return result


def _state(db, deck_id):
    return [dict(r) for r in db.execute(
        "SELECT * FROM deck_cards WHERE deck_id=? ORDER BY deck_card_id", (deck_id,))]


def _validate_deck(db, deck_id):
    row = db.execute("SELECT deck_name,deck_format FROM decks WHERE deck_id=? AND status='active'",
                     (deck_id,)).fetchone()
    if not row or row["deck_format"] != "Commander":
        raise ValueError("Choose an active Commander deck.")
    return row["deck_name"]


def _number(data, key, default, maximum, minimum=1):
    n = data.get(key, default)
    if type(n) is not int or not minimum <= n <= maximum:
        raise ValueError("Invalid upgrade " + key + ".")
    return n


class Suggestions:
    """Keep bounded, server-side proposals so the browser can select, never invent, swaps."""
    def __init__(self):
        self._items = OrderedDict()
        self._lock = Lock()

    def _save(self, deck_id, **item):
        token = token_urlsafe(24)
        with self._lock:
            self._items[deck_id, token] = item
            while len(self._items) > 64:
                self._items.popitem(last=False)
        return token

    def preview(self, db, deck_id, data):
        mode = data.get("mode", "Auto")
        if mode not in upgrade_model.TYPES:
            raise ValueError("Choose an upgrade type.")
        only = data.get("only") is not False
        cuts = data.get("cuts") is True
        _validate_deck(db, deck_id)
        deck = analysis.snapshot(db, deck_id, data, upgrades=True)
        if not deck["isCommander"]:
            raise ValueError("Upgrade suggestions are for Commander decks.")
        stock = _available(db)
        before = _state(db, deck_id)
        # Release the snapshot before the one-time model build and ranking.
        # Mutations check this exact deck state again in a write transaction.
        db.rollback()
        result = upgrade_model.recommend(
            db, deck, stock, only=only, cuts=cuts, mode=mode, allow=data.get("allow") is True,
            level=_number(data, "level", 3, 6), count=_number(data, "count", 9, 99),
            page=_number(data, "page", 0, 1000000, 0))
        pairs = result["pairs"]
        cards = _cards(db, pairs, stock)
        # Builder may be previewing an edit. Never apply that preview to different saved cards.
        def quantities(rows):
            counts = Counter()
            for uid, role, qty in rows:
                counts[uid, role or "main"] += qty
            return counts
        dirty = any(quantities((c["printing"], c["role"], c["quantity"]) for c in zone) !=
                    quantities((r["card_uuid"], r["deck_role"], r["quantity"]) for r in before
                               if r["deck_zone"] == name and r["quantity"] > 0)
                    for name, zone in (("deck", deck["cards"]), ("sideboard", deck["side"])))
        token = self._save(deck_id, pairs=pairs, cards=cards, before=before, only=only, dirty=dirty, cuts=cuts)
        return dict(result, cards=cards, token=token)

    def run(self, deck_id, data):
        action = data.get("action", "suggest")
        if action == "suggest":
            with closing(library.get_db_connection()) as db:
                db.execute("BEGIN")
                return self.preview(db, deck_id, data)
        with self._lock:
            plan = self._items.get((deck_id, str(data.get("token"))))
        if not plan or (action == "undo") != ("after" in plan):
            raise ValueError("This selection expired. Request new suggestions.")
        if action == "undo":
            return _undo(deck_id, plan)
        selection = data.get("selected")
        if (not isinstance(selection, list) or not 1 <= len(selection) <= len(plan["pairs"])
                or any(type(n) is not int or not 0 <= n < len(plan["pairs"]) for n in selection)
                or len(set(selection)) != len(selection)):
            raise ValueError("Select one or more suggestions.")
        pairs = [plan["pairs"][n] for n in selection]
        if action == "print":
            with closing(library.get_db_connection()) as db:
                name = _validate_deck(db, deck_id)
            title = f"{date.today().isoformat()} UPGRADE - {name or 'Untitled deck'}"[:160].rstrip()
            entries = [dict(card_uuid=p["add"], is_foil=bool(plan["cards"][p["add"]]["finish"])) for p in pairs]
            return dict(name=title, packageId=print_packages.create_package(title, entries))
        if action != "apply":
            raise ValueError("Unknown upgrade action.")
        after, inserted, removed = _apply(deck_id, plan, pairs)
        return dict(undo=self._save(deck_id, after=after, inserted=inserted, removed=removed))


def _require_current(db, deck_id, state):
    db.execute("BEGIN IMMEDIATE")
    _validate_deck(db, deck_id)
    if _state(db, deck_id) != state:
        raise ValueError("The deck changed. Reopen Deck Analysis to use the latest cards.")


def _apply(deck_id, plan, pairs):
    if plan["dirty"]:
        raise ValueError("Save your Deck Builder changes and reopen Deck Analysis before applying upgrades.")
    with closing(library.get_db_connection()) as db, db:
        _require_current(db, deck_id, plan["before"])
        free = _available(db) if plan["only"] else None
        inserted, removed = [], []
        now = deck_utc_now()
        for p in pairs:
            card = plan["cards"][p["add"]]
            if free is not None and free.get(p["add"]) != card["stock"]:
                raise ValueError("Availability changed. Request new suggestions.")
            old = None
            if plan["cuts"]:
                old = next((r for r in plan["before"] if r["card_uuid"] == p["out"]
                            and r["deck_zone"] == "deck" and r["quantity"] > 0
                            and (r["deck_role"] or "main") == "main"), None)
                if not old:
                    raise ValueError("The selected cut is no longer available.")
                removed.append(old)
                if old["quantity"] == 1:
                    db.execute("DELETE FROM deck_cards WHERE deck_card_id=?", (old["deck_card_id"],))
                else:
                    db.execute("UPDATE deck_cards SET quantity=quantity-1,updated_at_utc=? WHERE deck_card_id=?",
                               (now, old["deck_card_id"]))
            foil = bool(card["finish"])
            inserted.append(db.execute("""
                INSERT INTO deck_cards(deck_id,card_uuid,card_name,deck_zone,quantity,source_type,source_id,
                    is_basic_land,sheet_is_foil,foil_type,deck_role,stack_column,stack_order,display_order,
                    created_at_utc,updated_at_utc)
                VALUES (?,?,?,?,1,'manual_add',?,0,?,?,'main',?,?,?,?,?)""",
                (deck_id, p["add"], card["card_name"], "deck" if old else "sideboard", deck_id, int(foil),
                 "foil" if foil else "", old and old["stack_column"], old and old["stack_order"],
                 old["display_order"] if old else 0, now, now)).lastrowid)
        db.execute("UPDATE decks SET updated_at_utc=? WHERE deck_id=?", (now, deck_id))
        return _state(db, deck_id), inserted, removed


def _undo(deck_id, plan):
    with closing(library.get_db_connection()) as db, db:
        _require_current(db, deck_id, plan["after"])
        db.executemany("DELETE FROM deck_cards WHERE deck_card_id=?", [(k,) for k in plan["inserted"]])
        for old in plan["removed"]:
            if old["quantity"] == 1:
                db.execute(f"INSERT INTO deck_cards ({','.join(old)}) VALUES ({','.join('?' for _ in old)})",
                           tuple(old.values()))
            else:
                db.execute("UPDATE deck_cards SET quantity=?,updated_at_utc=? WHERE deck_card_id=?",
                           (old["quantity"], old["updated_at_utc"], old["deck_card_id"]))
        db.execute("UPDATE decks SET updated_at_utc=? WHERE deck_id=?", (deck_utc_now(), deck_id))
        return dict(undone=True)
