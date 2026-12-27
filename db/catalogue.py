"""Catalogue inventory. A row represents copies sharing a printing, finish, quality and artwork."""
from contextlib import closing
from datetime import datetime, timezone
import json
import re
from uuid import uuid4

from db import price_history
from db.card_finishes import automatic_finish, printing_finishes
from db.card_treatments import has_named_back, printing_treatments, scene_printings
from db.market_prices import CARD_QUALITIES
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
            -- Last successful scan per browser. No scan data or photos here.
            CREATE TABLE IF NOT EXISTS catalogue_scan_receipts (
                client TEXT PRIMARY KEY, token TEXT NOT NULL
            );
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
            -- An empty destination holds copies without assigning a deck or set.
            CREATE TABLE IF NOT EXISTS catalogue_reservations (
                entry_id TEXT NOT NULL, set_code TEXT NOT NULL,
                quantity INTEGER NOT NULL CHECK(quantity > 0),
                PRIMARY KEY (entry_id, set_code)
            );
            CREATE INDEX IF NOT EXISTS catalogue_reserved_set ON catalogue_reservations(set_code);
        """)
        price_history.ensure_schema(db)
        db.execute("BEGIN IMMEDIATE")
        columns = {col[1] for col in db.execute("PRAGMA table_info(catalogue_entries)")}
        if "quality" not in columns:
            db.execute("ALTER TABLE catalogue_entries ADD COLUMN quality TEXT NOT NULL DEFAULT 'NM'")
        if "upgrade" in columns:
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


def _sets(db):
    return {code: (name or code, kind == "custom", icon) for code, name, kind, icon in
            db.execute("SELECT set_code, set_name, set_type, local_icon_svg_path FROM sets WHERE set_code <> ''")}


def _assignments(db, decks):
    assigned = {}
    for key, deck, qty in db.execute("SELECT entry_id,deck_id,quantity FROM catalogue_assignments"):
        if str(deck) in decks:
            assigned.setdefault(key, {})[str(deck)] = qty
    return assigned


def _reservations(db):
    result = {}
    for key, code, count in db.execute("SELECT entry_id, set_code, quantity FROM catalogue_reservations"):
        row = result.setdefault(key, {"unavailable": 0, "setAssign": {}})
        if code:
            row["setAssign"][code] = count
        else:
            row["unavailable"] = count
    return result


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
    finishes = printing_finishes()
    scenes = scene_printings(db)
    rows = db.execute(f"""
        SELECT wanted.card_uuid, p.oracle_id, c.card_name, c.set_code, c.collector_number,
               c.rarity, c.type_line, c.mana_cost, c.mana_value, c.color_identity_json,
               s.set_name, s.local_icon_svg_path, g.oracle_text,
               {get_custom_draft_digital_set_sql('c.set_code', card_name_sql='c.card_name')},
               c.is_dual_faced, instr(c.promo_types_json, '"surgefoil"')>0, c.scryfall_id,
               c.layout, c.border_color, c.is_full_art, c.frame_effects_json, c.promo_types_json, c.colors_json
        FROM ({source}) AS wanted
        LEFT JOIN chaos_cards c ON c.card_uuid=wanted.card_uuid
        LEFT JOIN sets s ON s.set_code=c.set_code
        LEFT JOIN card_gameplay_printings p ON p.scryfall_id=c.scryfall_id
        LEFT JOIN card_gameplay g ON g.oracle_id=p.oracle_id
    """, args)
    cards = []
    for row in rows:
        *info, dual, surge, sid, layout, border, full_art, effects, promos, colors = row
        styles, foils = printing_treatments(scenes, info[0], info[3], info[4], layout, border,
                                           full_art, effects, promos)
        cards.append((*info, dual, surge, automatic_finish(finishes, sid, surge), sid, styles, foils,
                      has_named_back(layout, dual), colors))
    return cards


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
            WHERE e.removed=0 AND e.status=1 AND a.is_enabled=1 AND a.face_kind IN ('single','front')
            GROUP BY e.entry_id""")}


def snapshot():
    with closing(get_db_connection()) as db, db:
        db.execute("BEGIN")
        state = db.execute("SELECT * FROM catalogue_state").fetchone()
        decks = _decks(db)
        assigned = _assignments(db, decks)
        rows = [[key, uid, qty, status, finish, binder, json.loads(tags), position, assigned.get(key, {})]
                for key, uid, qty, status, finish, binder, tags, position in db.execute("""
                    SELECT entry_id,card_uuid,quantity,status,finish,binder,tags,position
                    FROM catalogue_entries WHERE removed=0""")]
        qualities = dict(db.execute("SELECT entry_id,quality FROM catalogue_entries WHERE removed=0 AND quality<>'NM'"))
        return dict(revision=state["revision"], binders=json.loads(state["binders"]), qualities=qualities,
                    decks=decks, rows=rows, cards=_cards(db), destinations=_sets(db),
                    reservations=_reservations(db),
                    scanReceipts=[row[0] for row in db.execute("SELECT token FROM catalogue_scan_receipts")])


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


def _validate(row, key, decks, binders, destinations, previous):
    if (not isinstance(row, dict) or row.get("id") != key or
            not isinstance(row.get("uid"), str) or
            not _integer(row.get("qty"), 1, 9999) or
            not _integer(row.get("binder"), -1, len(binders)-1) or
            not _integer(row.get("finish"), 0, 2) or
            not _integer(row.get("status"), 0, 2)):
        raise ValueError("Check the card, quantity, binder, status and finish.")
    if row.get("quality", "NM") not in CARD_QUALITIES:
        raise ValueError("Check the card quality.")
    _strings(row.get("tags"), "tag")
    assigned = row.get("assign")
    if (not isinstance(assigned, dict) or
            any(d not in decks or not _integer(n, 1, row["qty"]) for d, n in assigned.items())
            or sum(assigned.values()) > row["qty"]):
        raise ValueError("Check your assigned quantities and active decks.")
    # Older clients can edit tags or quantities without discarding reservations.
    unavailable = row.get("unavailable", previous.get("unavailable", 0))
    assigned_sets = row.get("setAssign", previous.get("setAssign", {}))
    if (not _integer(unavailable, 0, row["qty"]) or not isinstance(assigned_sets, dict)
            or any(not _integer(n, 1, row["qty"]) or
                   (code not in destinations and n > previous.get("setAssign", {}).get(code, 0))
                   for code, n in assigned_sets.items())
            or sum(assigned.values()) + sum(assigned_sets.values()) + unavailable > row["qty"]):
        raise ValueError("Check the set and the number of available copies.")
    if row["status"] == 2 and (assigned or assigned_sets or unavailable):
        raise ValueError("Only copies on hand can be reserved.")
    return {**assigned_sets, **({"": unavailable} if unavailable else {})}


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


def _copy_key(uid, status, finish, binder, tags, quality, implicit):
    return (uid, status, finish or implicit.get(uid, 0), binder, quality,
            tuple(sorted(tag.casefold() for tag in tags)))


def _implicit_finishes(db, printings):
    finishes = printing_finishes()
    return {uid: automatic_finish(finishes, sid, surge) for uid, sid, surge in db.execute("""
        SELECT card_uuid, scryfall_id, instr(promo_types_json, '"surgefoil"')>0
        FROM chaos_cards WHERE card_uuid IN (SELECT value FROM json_each(?))
    """, (json.dumps(printings),))}


def _stock(db, printings, implicit):
    """Eligible lots in stable order. Keep custom proxy artwork on its own entry."""
    for key, uid, status, finish, binder, tags, qty, quality in db.execute("""
        SELECT e.entry_id,e.card_uuid,e.status,e.finish,e.binder,e.tags,e.quantity,e.quality
        FROM catalogue_entries e
        WHERE e.removed=0 AND e.quantity<9999
          AND e.card_uuid IN (SELECT value FROM json_each(?))
          AND (e.status<>1 OR NOT EXISTS (
              SELECT 1 FROM alternate_image_isolation a
              WHERE a.image_scope_id=e.alternate_image_scope_id
                AND a.card_uuid=e.card_uuid AND a.is_enabled=1))
        ORDER BY e.position
    """, (json.dumps(printings),)):
        yield key, qty, _copy_key(uid, status, finish, binder, json.loads(tags), quality, implicit)


def _merge_moved_copies(db, moved, revision, decks):
    """Consolidate incoming lots only. Existing deliberate splits stay separate."""
    printings = list(set(moved.values()))
    implicit = _implicit_finishes(db, printings)
    destinations, incoming, updates = {}, [], {}
    for key, qty, match in _stock(db, printings, implicit):
        if key in moved:
            incoming.append((key, qty, match))
        else:
            destinations.setdefault(match, (key, qty))

    for source, qty, match in incoming:
        target, count = destinations.get(match, (source, 0))
        if not count or count + qty > 9999:
            destinations[match] = source, qty
            continue
        # The source has already passed normal validation. Move all its holds,
        # including unavailable copies (the empty set code), into the survivor.
        for table, column in (("catalogue_assignments", "deck_id"), ("catalogue_reservations", "set_code")):
            db.execute(f"""
                INSERT INTO {table}(entry_id,{column},quantity)
                SELECT ?,{column},quantity FROM {table} WHERE entry_id=?
                ON CONFLICT(entry_id,{column}) DO UPDATE SET quantity=quantity+excluded.quantity
            """, (target, source))
            db.execute(f"DELETE FROM {table} WHERE entry_id=?", (source,))
        db.execute("UPDATE catalogue_entries SET quantity=? WHERE entry_id=?", (count + qty, target))
        db.execute("UPDATE catalogue_entries SET removed=? WHERE entry_id=?", (revision + 1, source))
        destinations[match] = target, count + qty
        updates[source] = None
        updates[target] = {"qty": count + qty}

    if updates:
        assigned, reserved = _assignments(db, decks), _reservations(db)
        for key, patch in updates.items():
            if patch is not None:
                patch.update(assign=assigned.get(key, {}), setAssign={}, unavailable=0)
                patch.update(reserved.get(key, {}))
    return updates


def _add_copies(db, changes, decks, binders, destinations):
    """Match normal additions against inventory inside the revision-checked write."""
    for key, row in changes.items():
        if not re.fullmatch("[0-9a-f]{32}", key):
            raise ValueError("Invalid entry.")
        held = _validate(row, key, decks, binders, destinations, {})
        if row.get("splitFrom") or row["assign"] or held:
            raise ValueError("Add new copies before assigning them.")
    if db.execute("SELECT 1 FROM catalogue_entries WHERE entry_id IN "
                  "(SELECT value FROM json_each(?)) LIMIT 1", (json.dumps(list(changes)),)).fetchone():
        raise StaleCatalogue("This addition was already saved. Reload the catalogue.")

    printings = list({row["uid"] for row in changes.values()})
    implicit = _implicit_finishes(db, printings)
    stock = {}
    for key, qty, match in _stock(db, printings, implicit):
        stock.setdefault(match, (key, qty))

    fresh, targets, quantities = {}, {}, {}
    for source, row in changes.items():
        match = _copy_key(row["uid"], row["status"], row["finish"], row["binder"],
                          row["tags"], row.get("quality", "NM"), implicit)
        key, qty = stock.get(match, (source, 0))
        if qty:
            total = min(9999, qty + row["qty"])
            quantities[key] = total
            if key in fresh:
                fresh[key]["qty"] = total
            remaining = qty + row["qty"] - total
        else:
            remaining = row["qty"]
        if remaining:
            key = source
            fresh[key] = dict(row, qty=remaining, finish=match[2])
            quantities[key] = remaining
        targets[source] = key
        stock[match] = key, quantities[key]
    db.executemany("UPDATE catalogue_entries SET quantity=? WHERE entry_id=?",
                   ((qty, key) for key, qty in quantities.items() if key not in fresh))
    return fresh, {"targets": targets, "quantities": quantities}


def change(payload):
    """Save only edited entries. Retain removed scopes for the one-step Undo."""
    changes = payload.get("changes")
    if not isinstance(changes, dict):
        raise ValueError("Choose entries to save.")
    binders = payload.get("binders")
    if not isinstance(binders, list) or any(
            not isinstance(b, dict) or not isinstance(b.get("includeInUpgrades", True), bool)
            or not isinstance(b.get("showSubfolders", False), bool)
            or not isinstance(b.get("priceHistory", False), bool)
            or b.get("historyInterval", "Week") not in price_history.INTERVALS
            or not _integer(b.get("defaultStatus", 0), 0, 2)
            or not _integer(b.get("defaultFinish", 0), 0, 2)
            for b in binders):
        raise ValueError("Check your binder settings.")
    siblings = {}
    checked = set()
    for i, binder in enumerate(binders):
        color = binder.get("iconColor", "")
        if not isinstance(color, str) or (color and not re.fullmatch(r"#[0-9a-fA-F]{6}", color)):
            raise ValueError("Choose an icon color.")
        if "order" in binder and not _integer(binder["order"], 0, len(binders)-1):
            raise ValueError("Check the binder order.")
        icon = binder.get("icon", "")
        if not isinstance(icon, str) or (icon and not re.fullmatch(r"set:[^\\/\r\n]+|svg:[A-Za-z0-9+/]+={0,2}", icon)):
            raise ValueError("Choose a set symbol or an SVG icon.")
        parent = binder.get("parent", -1)
        if not _integer(parent, -1, len(binders)-1):
            raise ValueError("Choose an existing parent binder.")
        siblings.setdefault(parent, []).append(binder.get("name"))
    for names in siblings.values():
        _strings(names, "binder")
    for i in range(len(binders)):
        path = set()
        while i != -1 and i not in checked:
            if i in path:
                raise ValueError("A binder cannot be moved inside itself or one of its folders.")
            path.add(i)
            i = binders[i].get("parent", -1)
        checked.update(path)
    binders = [{
        "name": b["name"], "parent": b.get("parent", -1),
        **({"icon": b["icon"]} if b.get("icon") else {}),
        **({"iconColor": b["iconColor"]} if b.get("iconColor") else {}),
        **({"order": b["order"]} if "order" in b else {}),
        "includeInUpgrades": b.get("includeInUpgrades", True),
        "showSubfolders": b.get("showSubfolders", False),
        "priceHistory": b.get("priceHistory", False),
        "historyInterval": b.get("historyInterval", "Week"),
        "defaultStatus": b.get("defaultStatus", 0), "defaultFinish": b.get("defaultFinish", 0),
        "defaultTags": _strings(b.get("defaultTags", []), "default tag"),
    } for b in binders]
    if any("," in tag for b in binders for tag in b["defaultTags"]):
        raise ValueError("Separate tags with commas.")
    with closing(get_db_connection()) as db, db:
        db.execute("BEGIN IMMEDIATE")
        revision = _check_revision(db, payload.get("revision"))
        history_before = price_history.before_edit(db)
        decks = _decks(db)
        destinations = _sets(db)
        reservations = _reservations(db)
        merged = {}
        receipt = payload.get("scanReceipt")
        if receipt is not None:
            if (payload.get("add") is not True or not changes or not isinstance(receipt, dict)
                    or any(not isinstance(receipt.get(k), str) or not re.fullmatch("[a-f0-9]{32}", receipt[k])
                           for k in ("client", "token"))):
                raise ValueError("Invalid scan receipt.")
            # Commit with the inventory update, including when every copy merges
            # into an older entry and none of the submitted IDs survives.
            saved = db.execute("SELECT token FROM catalogue_scan_receipts WHERE client=?",
                               (receipt["client"],)).fetchone()
            if saved and saved[0] == receipt["token"]:
                raise StaleCatalogue("This scan batch was already added. Reload the catalogue.")
            db.execute("INSERT OR REPLACE INTO catalogue_scan_receipts VALUES (?, ?)",
                       (receipt["client"], receipt["token"]))
        if payload.get("add") is True:
            changes, merged = _add_copies(db, changes, decks, binders, destinations)
        # An undo can resurrect only rows removed by the immediately previous transaction.
        fresh, positions, moved = set(), {}, {}
        for key, row in changes.items():
            if not re.fullmatch("[0-9a-f]{32}", key):
                raise ValueError("Invalid entry.")
            old = db.execute("SELECT * FROM catalogue_entries WHERE entry_id=?", (key,)).fetchone()
            db.execute("DELETE FROM catalogue_assignments WHERE entry_id=?", (key,))
            db.execute("DELETE FROM catalogue_reservations WHERE entry_id=?", (key,))
            if row is None:
                if not old or old["removed"]:
                    raise ValueError("This entry is no longer available.")
                db.execute("UPDATE catalogue_entries SET removed=? WHERE entry_id=?", (revision+1, key))
                continue
            held = _validate(row, key, decks, binders, destinations, reservations.get(key, {}))
            if old and old["card_uuid"] != row["uid"]:
                raise ValueError("Use Change Printing to select another edition.")
            if not old:
                if not db.execute("SELECT 1 FROM chaos_cards WHERE card_uuid=?", (row["uid"],)).fetchone():
                    raise ValueError("That printing is no longer in the card library.")
                fresh.add(row["uid"])
            elif not old["removed"] and old["binder"] != row["binder"]:
                moved[key] = row["uid"]
            scope = old["alternate_image_scope_id"] if old else _scope(db, row)
            db.execute("""
                INSERT INTO catalogue_entries(entry_id,card_uuid,quantity,status,finish,binder,tags,
                                              alternate_image_scope_id,quality)
                VALUES (?,?,?,?,?,?,?,?,?)
                ON CONFLICT(entry_id) DO UPDATE SET quantity=excluded.quantity,status=excluded.status,
                    finish=excluded.finish,binder=excluded.binder,tags=excluded.tags,quality=excluded.quality,removed=0""",
                       (key, row["uid"], row["qty"], row["status"], row["finish"], row["binder"],
                        json.dumps(row["tags"]), scope, row.get("quality", old["quality"] if old else "NM")))
            if not old:
                positions[key] = db.execute("SELECT last_insert_rowid()").fetchone()[0]
            db.executemany("INSERT INTO catalogue_assignments VALUES (?,?,?)",
                           [(key, int(d), qty) for d, qty in row["assign"].items()])
            db.executemany("INSERT INTO catalogue_reservations VALUES (?,?,?)",
                           [(key, code, qty) for code, qty in held.items()])
        if moved and payload.get("undo") is not True:
            merged["moveUpdates"] = _merge_moved_copies(db, moved, revision, decks)
        db.execute("DELETE FROM catalogue_entries WHERE removed>0 AND removed<=?", (revision,))
        if db.execute("SELECT 1 FROM catalogue_entries WHERE removed=0 AND binder>=? LIMIT 1",
                      (len(binders),)).fetchone():
            raise ValueError("Move the entries out of this binder first.")
        price_history.after_edit(db, history_before, binders)
        db.execute("UPDATE catalogue_state SET binders=?", (json.dumps(binders),))
        _advance(db)
        return dict(revision=revision+1, cards=_cards(db, fresh), positions=positions, **merged)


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
        history_before = price_history.before_edit(db)
        db.execute("UPDATE catalogue_entries SET card_uuid=? WHERE entry_id=?", (uid, key))
        price_history.after_edit(db, history_before)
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
