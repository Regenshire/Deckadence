"""Catalogue inventory. A row represents copies sharing a printing, finish and artwork."""
from contextlib import closing
from datetime import datetime, timezone
import json
import re
from uuid import uuid4

from db.database import (get_db_connection, ensure_isolation_storage_schema,
                         catalogue_printing_condition, clone_alternate_image_scope, get_custom_draft_digital_set_sql)


def ensure_schema():
    with closing(get_db_connection()) as db, db:
        db.executescript("""
            CREATE TABLE IF NOT EXISTS catalogue_state (
                singleton INTEGER PRIMARY KEY CHECK(singleton = 1),
                revision INTEGER NOT NULL DEFAULT 0, binders TEXT NOT NULL DEFAULT '[]'
            );
            INSERT OR IGNORE INTO catalogue_state(singleton) VALUES (1);
            CREATE TABLE IF NOT EXISTS catalogue_entries (
                position INTEGER PRIMARY KEY AUTOINCREMENT,
                entry_id TEXT NOT NULL UNIQUE, card_uuid TEXT NOT NULL,
                quantity INTEGER NOT NULL CHECK(quantity BETWEEN 1 AND 9999),
                status INTEGER NOT NULL CHECK(status BETWEEN 0 AND 2),
                finish INTEGER NOT NULL CHECK(finish BETWEEN 0 AND 2),
                binder INTEGER NOT NULL, tags TEXT NOT NULL,
                alternate_image_scope_id TEXT NOT NULL UNIQUE,
                removed INTEGER NOT NULL DEFAULT 0
            );
            CREATE INDEX IF NOT EXISTS catalogue_printing ON catalogue_entries(card_uuid);
            CREATE TABLE IF NOT EXISTS catalogue_assignments (
                entry_id TEXT NOT NULL, deck_id INTEGER NOT NULL,
                quantity INTEGER NOT NULL CHECK(quantity > 0),
                PRIMARY KEY (entry_id, deck_id)
            );
        """)
        db.execute("BEGIN IMMEDIATE")
        if "upgrade" in {col[1] for col in db.execute("PRAGMA table_info(catalogue_entries)")}:
            # Availability now follows assignments. Preserve the existing binder indexes
            # and invalidate old open tabs so they cannot overwrite the new settings.
            names = json.loads(db.execute("SELECT binders FROM catalogue_state").fetchone()[0])
            binders = [{"name": name, "includeInUpgrades": True} for name in names]
            db.execute("ALTER TABLE catalogue_entries DROP COLUMN upgrade")
            db.execute("UPDATE catalogue_state SET binders=?, revision=revision+1",
                       (json.dumps(binders),))
        ensure_isolation_storage_schema(db)


class StaleCatalogue(ValueError):
    pass


def _check_revision(db, revision):
    state = db.execute("SELECT * FROM catalogue_state WHERE singleton=1").fetchone()
    if type(revision) is not int or revision != state["revision"]:
        raise StaleCatalogue("The catalogue changed in another window. Reload it before continuing.")
    return state["revision"]


def _advance(db):
    db.execute("UPDATE catalogue_state SET revision=revision+1")


def _decks(db):
    return {str(r[0]): r[1] or "Untitled deck" for r in db.execute(
        "SELECT deck_id, deck_name FROM decks WHERE status='active'")}


def _cards(db, ids=None):
    # One row per distinct printing. No card images or per-entry gameplay queries.
    if ids is None:
        source = "SELECT DISTINCT card_uuid FROM catalogue_entries WHERE removed=0"
        args = ()
    elif not ids:
        return []
    else:
        source = "SELECT value AS card_uuid FROM json_each(?)"
        args = (json.dumps(sorted(ids)),)
    return [tuple(r) for r in db.execute(f"""
        SELECT wanted.card_uuid, p.oracle_id, c.card_name, c.set_code, c.collector_number,
               c.rarity, c.type_line, c.mana_cost, c.mana_value, c.color_identity_json,
               s.set_name, s.local_icon_svg_path, g.oracle_text,
               {get_custom_draft_digital_set_sql('c.set_code', card_name_sql='c.card_name')}
        FROM ({source}) AS wanted
        LEFT JOIN chaos_cards c ON c.card_uuid=wanted.card_uuid
        LEFT JOIN sets s ON s.set_code=c.set_code
        LEFT JOIN card_gameplay_printings p ON p.scryfall_id=c.scryfall_id
        LEFT JOIN card_gameplay g ON g.oracle_id=p.oracle_id
    """, args)]


def matching_printings(uuids, status):
    """Keep checked printings eligible across pages when the catalogue filter changes."""
    if not isinstance(uuids, list) or not all(isinstance(uid, str) for uid in uuids) or not isinstance(status, str):
        raise ValueError("Check the selected printings and catalogue status.")
    with closing(get_db_connection()) as db:
        rows = db.execute(f"""
            SELECT cc.card_uuid FROM chaos_cards cc
            WHERE cc.card_uuid IN (SELECT value FROM json_each(?))
              AND {catalogue_printing_condition(status)}
        """, (json.dumps(uuids),))
        return [row[0] for row in rows]


def artwork():
    """Read only active front images for the current printing in each entry."""
    with closing(get_db_connection()) as db:
        return {row[0]: "yes_remove_bleed" if row[1] else "yes_no_bleed" for row in db.execute("""
            SELECT e.entry_id, MAX(a.remove_bleed)
            FROM alternate_image_isolation a
            JOIN catalogue_entries e ON e.alternate_image_scope_id=a.image_scope_id
                                    AND e.card_uuid=a.card_uuid
            WHERE e.removed=0 AND a.is_enabled=1 AND a.face_kind IN ('single','front')
            GROUP BY e.entry_id""")}


def snapshot():
    with closing(get_db_connection()) as db, db:
        db.execute("BEGIN")
        state = db.execute("SELECT * FROM catalogue_state").fetchone()
        decks = _decks(db)
        assigned = {}
        for key, deck, qty in db.execute("SELECT entry_id,deck_id,quantity FROM catalogue_assignments"):
            if str(deck) in decks:
                assigned.setdefault(key, {})[str(deck)] = qty
        rows = [[key, uid, qty, status, finish, binder, json.loads(tags), position, assigned.get(key, {})]
                for key, uid, qty, status, finish, binder, tags, position in db.execute("""
                    SELECT entry_id,card_uuid,quantity,status,finish,binder,tags,position
                    FROM catalogue_entries WHERE removed=0""")]
        return dict(revision=state["revision"], binders=json.loads(state["binders"]),
                    decks=decks, rows=rows, cards=_cards(db))


def _strings(values, field):
    if not isinstance(values, list) or any(
            not isinstance(v, str) or not 0 < len(v.strip()) <= 40 or v != v.strip()
            for v in values):
        raise ValueError(f"Each {field} must contain 1 to 40 characters.")
    if len({v.casefold() for v in values}) != len(values):
        raise ValueError(f"Each {field} needs a unique name.")
    return values


def _integer(value, minimum, maximum):
    return type(value) is int and minimum <= value <= maximum


def _validate(row, key, decks, binders):
    if (not isinstance(row, dict) or row.get("id") != key or
            not isinstance(row.get("uid"), str) or
            not _integer(row.get("qty"), 1, 9999) or
            not _integer(row.get("binder"), -1, len(binders)-1) or
            not _integer(row.get("finish"), 0, 2) or
            not _integer(row.get("status"), 0, 2)):
        raise ValueError("Check the card, quantity, binder, status and finish.")
    _strings(row.get("tags"), "tag")
    assigned = row.get("assign")
    if (not isinstance(assigned, dict) or
            any(d not in decks or not _integer(n, 1, row["qty"]) for d, n in assigned.items())
            or sum(assigned.values()) > row["qty"]):
        raise ValueError("Check your assigned quantities and active decks.")
    if row["status"] == 2 and (assigned or row["binder"] != -1):
        raise ValueError("Wish list cards cannot be assigned to a deck or stored in a binder.")


def _scope(db, row):
    if row.get("splitFrom"):
        src = db.execute("""SELECT alternate_image_scope_id FROM catalogue_entries
                            WHERE entry_id=? AND card_uuid=? AND removed=0""",
                         (str(row["splitFrom"]), row["uid"])).fetchone()
        if not src:
            raise ValueError("Choose a matching entry to split.")
        return clone_alternate_image_scope(db, src[0])
    scope = uuid4().hex
    db.execute("""INSERT INTO alternate_image_scopes(image_scope_id,created_at_utc)
                  VALUES (?,?)""", (scope, datetime.now(timezone.utc).isoformat()))
    return scope


def change(payload):
    """Save only edited entries. Retain removed scopes for the one-step Undo."""
    changes = payload.get("changes")
    if not isinstance(changes, dict):
        raise ValueError("Choose entries to save.")
    binders = payload.get("binders")
    if not isinstance(binders, list) or any(
            not isinstance(b, dict) or not isinstance(b.get("includeInUpgrades", True), bool)
            for b in binders):
        raise ValueError("Check your binder settings.")
    _strings([b.get("name") for b in binders], "binder")
    binders = [{"name": b["name"], "includeInUpgrades": b.get("includeInUpgrades", True)}
               for b in binders]
    with closing(get_db_connection()) as db, db:
        db.execute("BEGIN IMMEDIATE")
        revision = _check_revision(db, payload.get("revision"))
        decks = _decks(db)
        # An undo can resurrect only rows removed by the immediately previous transaction.
        fresh, positions = set(), {}
        for key, row in changes.items():
            if not re.fullmatch("[0-9a-f]{32}", key):
                raise ValueError("Invalid entry.")
            old = db.execute("SELECT * FROM catalogue_entries WHERE entry_id=?", (key,)).fetchone()
            db.execute("DELETE FROM catalogue_assignments WHERE entry_id=?", (key,))
            if row is None:
                if not old or old["removed"]:
                    raise ValueError("This entry is no longer available.")
                db.execute("UPDATE catalogue_entries SET removed=? WHERE entry_id=?", (revision+1, key))
                continue
            _validate(row, key, decks, binders)
            if old and old["card_uuid"] != row["uid"]:
                raise ValueError("Use Change Printing to select another edition.")
            if not old:
                if not db.execute("SELECT 1 FROM chaos_cards WHERE card_uuid=?", (row["uid"],)).fetchone():
                    raise ValueError("That printing is no longer in the card library.")
                fresh.add(row["uid"])
            scope = old["alternate_image_scope_id"] if old else _scope(db, row)
            db.execute("""
                INSERT INTO catalogue_entries(entry_id,card_uuid,quantity,status,finish,binder,tags,
                                              alternate_image_scope_id)
                VALUES (?,?,?,?,?,?,?,?)
                ON CONFLICT(entry_id) DO UPDATE SET quantity=excluded.quantity,status=excluded.status,
                    finish=excluded.finish,binder=excluded.binder,tags=excluded.tags,removed=0""",
                       (key, row["uid"], row["qty"], row["status"], row["finish"], row["binder"],
                        json.dumps(row["tags"]), scope))
            if not old:
                positions[key] = db.execute("SELECT last_insert_rowid()").fetchone()[0]
            db.executemany("INSERT INTO catalogue_assignments VALUES (?,?,?)",
                           [(key, int(d), qty) for d, qty in row["assign"].items()])
        db.execute("DELETE FROM catalogue_entries WHERE removed>0 AND removed<=?", (revision,))
        if db.execute("SELECT 1 FROM catalogue_entries WHERE removed=0 AND binder>=? LIMIT 1",
                      (len(binders),)).fetchone():
            raise ValueError("Move the entries out of this binder first.")
        db.execute("UPDATE catalogue_state SET binders=?", (json.dumps(binders),))
        _advance(db)
        return dict(revision=revision+1, cards=_cards(db, fresh), positions=positions)


def change_printing(key, revision, uid):
    with closing(get_db_connection()) as db, db:
        db.execute("BEGIN IMMEDIATE")
        _check_revision(db, revision)
        row = db.execute("""SELECT old.card_name, new.card_name, a.oracle_id, b.oracle_id
            FROM catalogue_entries e JOIN chaos_cards old ON old.card_uuid=e.card_uuid
            JOIN chaos_cards new ON new.card_uuid=?
            LEFT JOIN card_gameplay_printings a ON a.scryfall_id=old.scryfall_id
            LEFT JOIN card_gameplay_printings b ON b.scryfall_id=new.scryfall_id
            WHERE e.entry_id=? AND e.removed=0""", (uid, key)).fetchone()
        if not row or not (row[2] == row[3] if row[2] and row[3] else
                           row[0].casefold() == row[1].casefold()):
            raise ValueError("Choose a printing of the same card.")
        db.execute("DELETE FROM catalogue_entries WHERE removed>0")
        db.execute("UPDATE catalogue_entries SET card_uuid=? WHERE entry_id=?", (uid, key))
        _advance(db)
        return dict(revision=revision+1, cards=_cards(db, {uid}), entry=key, uid=uid)


def print_selection(ids, revision, quantities):
    if (not isinstance(ids, list) or not ids or not all(isinstance(i, str) for i in ids)
            or len(set(ids)) != len(ids)):
        raise ValueError("Select at least one catalogue entry.")
    with closing(get_db_connection()) as db, db:
        db.execute("BEGIN")
        _check_revision(db, revision)
        rows = db.execute("""
            SELECT c.*, e.alternate_image_scope_id AS image_scope_id, e.quantity AS copies,
                   e.finish AS catalogue_finish
            FROM json_each(?) j JOIN catalogue_entries e ON e.entry_id=j.value
            JOIN chaos_cards c ON c.card_uuid=e.card_uuid
            WHERE e.removed=0 ORDER BY j.key""", (json.dumps(ids),)).fetchall()
        if len(rows) != len(ids):
            raise ValueError("A selected printing is missing. Reload and check your selection.")
        count = sum(r["copies"] for r in rows) if quantities else len(rows)
        if count > 10000:
            raise ValueError("Please print in batches of up to 10,000 cards.")
        cards = []
        for r in rows:
            foil = bool(r["catalogue_finish"])
            card = dict(r, sheet_is_foil=int(foil), foil_type="foil" if foil else "",
                        finish_type="foil" if foil else "normal")
            cards.extend(card.copy() for _ in range(r["copies"] if quantities else 1))
        return cards
