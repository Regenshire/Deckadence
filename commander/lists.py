"""Named import destinations and the saved sources that can refresh them."""
from contextlib import closing

from db.database import ensure_column_exists, get_db_connection
from . import PROVIDERS, scrycheck


def ensure_schema(db):
    db.executescript("""
        CREATE TABLE IF NOT EXISTS deck_commander_lists (
            commander_list_id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            default_provider TEXT NOT NULL DEFAULT ''
        );
        CREATE TABLE IF NOT EXISTS deck_commander_list_items (
            commander_list_id INTEGER NOT NULL REFERENCES deck_commander_lists ON DELETE CASCADE,
            deck_id INTEGER NOT NULL REFERENCES decks ON DELETE CASCADE,
            PRIMARY KEY(commander_list_id, deck_id)
        );
        CREATE INDEX IF NOT EXISTS idx_commander_membership ON deck_commander_list_items(deck_id);
        CREATE TABLE IF NOT EXISTS deck_commander_profiles (
            commander_list_id INTEGER NOT NULL REFERENCES deck_commander_lists ON DELETE CASCADE,
            owner TEXT NOT NULL COLLATE NOCASE,
            PRIMARY KEY(commander_list_id, owner)
        );
        CREATE TABLE IF NOT EXISTS deck_commander_imports (
            deck_id INTEGER PRIMARY KEY REFERENCES decks ON DELETE CASCADE,
            signature TEXT NOT NULL, strategy TEXT NOT NULL, plan TEXT NOT NULL
        );
        CREATE TRIGGER IF NOT EXISTS delete_commander_membership AFTER DELETE ON decks BEGIN
            DELETE FROM deck_commander_list_items WHERE deck_id=OLD.deck_id;
            DELETE FROM deck_commander_imports WHERE deck_id=OLD.deck_id;
        END;
    """)
    # Lists created before provider preferences inherit the browser selection.
    if not any(row[1] == "default_provider" for row in db.execute("PRAGMA table_info(deck_commander_lists)")):
        db.execute("BEGIN IMMEDIATE")
        ensure_column_exists(db.cursor(), "deck_commander_lists", "default_provider", "TEXT NOT NULL DEFAULT ''")


def catalog():
    with closing(get_db_connection()) as db:
        lists = {r[0]:dict(id=str(r[0]), name=r[1], defaultProvider=r[2] if r[2] in PROVIDERS else "",
                           members=[], profiles=[]) for r in db.execute(
            "SELECT commander_list_id,name,default_provider FROM deck_commander_lists ORDER BY name COLLATE NOCASE")}
        if any(item["defaultProvider"] == "scrycheck" for item in lists.values()) and not scrycheck.configured():
            for item in lists.values():
                if item["defaultProvider"] == "scrycheck":
                    item["defaultProvider"] = ""
        for lid, deck in db.execute("""SELECT commander_list_id,deck_id FROM deck_commander_list_items
                                      JOIN decks USING(deck_id) WHERE status='active'"""):
            if lid in lists:
                lists[lid]["members"].append(str(deck))
        for lid, owner in db.execute("SELECT commander_list_id,owner FROM deck_commander_profiles ORDER BY owner"):
            if lid in lists:
                lists[lid]["profiles"].append(owner)
        return list(lists.values())


def clear_provider(provider):
    with closing(get_db_connection()) as db, db:
        db.execute("UPDATE deck_commander_lists SET default_provider='' WHERE default_provider=?", (provider,))


def target(value, db=None):
    if value is None or value == "":
        return None
    if db is None:
        with closing(get_db_connection()) as conn:
            return target(value, conn)
    if not str(value).isascii() or not str(value).isdigit() or len(str(value)) > 15 or not db.execute(
            "SELECT 1 FROM deck_commander_lists WHERE commander_list_id=?", (value,)).fetchone():
        raise ValueError("This deck list no longer exists. Reload the library.")
    return int(value)


def change(data):
    action, name = data.get("action"), data.get("name")
    if action in ("create", "rename") and (not isinstance(name, str) or not name.strip() or len(name) > 80):
        raise ValueError("Enter a list name up to 80 characters.")
    ids = data.get("ids", [])
    if not isinstance(ids, list) or any(not str(i).isdigit() or len(str(i)) > 15 for i in ids):
        raise ValueError("Choose decks to add or remove.")
    with closing(get_db_connection()) as db, db:
        db.execute("BEGIN IMMEDIATE")
        lid = target(data.get("list"), db)
        if action != "create" and not lid:
            raise ValueError("Choose a saved list.")
        if action in ("create", "rename"):
            name = name.strip()
            if db.execute("""SELECT 1 FROM deck_commander_lists WHERE name=? COLLATE NOCASE
                             AND commander_list_id!=?""", (name, lid or 0)).fetchone():
                raise ValueError("That list name is already in use.")
            if action == "create":
                lid = db.execute("INSERT INTO deck_commander_lists(name) VALUES(?)", (name,)).lastrowid
            else:
                db.execute("UPDATE deck_commander_lists SET name=? WHERE commander_list_id=?", (name, lid))
            if "defaultProvider" in data:
                provider = data["defaultProvider"]
                if not isinstance(provider, str) or (provider and provider not in PROVIDERS):
                    raise ValueError("Choose a supported default scoring provider.")
                if provider == "scrycheck" and not scrycheck.configured():
                    raise ValueError(scrycheck.MISSING_KEY)
                db.execute("UPDATE deck_commander_lists SET default_provider=? WHERE commander_list_id=?", (provider, lid))
        if action in ("add", "create"):
            db.executemany("""INSERT OR IGNORE INTO deck_commander_list_items
                              SELECT ?,deck_id FROM decks WHERE deck_id=? AND status='active'""", [(lid, i) for i in ids])
        elif action == "remove":
            db.executemany("DELETE FROM deck_commander_list_items WHERE commander_list_id=? AND deck_id=?",
                           [(lid, i) for i in ids])
        elif action == "unlink":
            db.execute("DELETE FROM deck_commander_profiles WHERE commander_list_id=? AND owner=?", (lid, data.get("owner")))
        elif action == "delete":
            db.execute("DELETE FROM deck_commander_profiles WHERE commander_list_id=?", (lid,))
            db.execute("DELETE FROM deck_commander_list_items WHERE commander_list_id=?", (lid,))
            db.execute("DELETE FROM deck_commander_lists WHERE commander_list_id=?", (lid,))
            return ""
        elif action != "rename":
            raise ValueError("Unknown list action.")
        return str(lid)


def remember(db, lid, deck_id, owner):
    if lid:
        target(lid, db)
        db.execute("INSERT OR IGNORE INTO deck_commander_list_items VALUES (?,?)", (lid, deck_id))
        if owner:
            db.execute("INSERT OR IGNORE INTO deck_commander_profiles VALUES (?,?)", (lid, owner))
