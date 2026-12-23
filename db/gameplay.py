"""Local gameplay catalog, independent of the image and printing indexes."""
from contextlib import closing
from datetime import datetime, timezone
import json
from pathlib import Path

from db.database import get_db_connection


SOURCE_KEY = "gameplay_catalog_v1"
CATEGORIES = {"advantage", "combo", "disruption", "fastmana", "tutor"}


def initialize_schema(cursor):
    # No foreign keys to cards/chaos_cards. Normal card refresh replaces those rows.
    cursor.execute("""CREATE TABLE IF NOT EXISTS card_gameplay (
        oracle_id TEXT PRIMARY KEY NOT NULL,
        card_name TEXT NOT NULL, layout TEXT NOT NULL,
        type_line TEXT, mana_cost TEXT, mana_value REAL, oracle_text TEXT,
        power TEXT, toughness TEXT, loyalty TEXT, defense TEXT,
        colors_json TEXT, color_identity_json TEXT NOT NULL, keywords_json TEXT NOT NULL,
        produced_mana_json TEXT, legalities_json TEXT NOT NULL, commander_legality TEXT NOT NULL,
        has_paper_printing INTEGER NOT NULL, rulings_json TEXT
    )""")
    cursor.execute("""CREATE TABLE IF NOT EXISTS card_gameplay_faces (
        oracle_id TEXT NOT NULL REFERENCES card_gameplay(oracle_id),
        face_index INTEGER NOT NULL, face_name TEXT NOT NULL, type_line TEXT,
        mana_cost TEXT, mana_value REAL, oracle_text TEXT, power TEXT, toughness TEXT,
        loyalty TEXT, defense TEXT, colors_json TEXT,
        PRIMARY KEY (oracle_id, face_index)
    )""")
    cursor.execute("""CREATE TABLE IF NOT EXISTS card_gameplay_printings (
        scryfall_id TEXT PRIMARY KEY NOT NULL,
        oracle_id TEXT NOT NULL REFERENCES card_gameplay(oracle_id)
    )""")
    cursor.execute("""CREATE INDEX IF NOT EXISTS idx_gameplay_printings_oracle
                      ON card_gameplay_printings(oracle_id)""")
    cursor.execute("""CREATE TABLE IF NOT EXISTS card_game_changers (
        oracle_id TEXT PRIMARY KEY NOT NULL REFERENCES card_gameplay(oracle_id),
        category TEXT NOT NULL
    )""")
    # Observations are dated by this installation, not by an inferred Wizards effective date.
    cursor.execute("""CREATE TABLE IF NOT EXISTS card_game_changer_history (
        change_id INTEGER PRIMARY KEY, oracle_id TEXT NOT NULL,
        previous_category TEXT, category TEXT, observed_at_utc TEXT NOT NULL,
        mtgjson_version TEXT, scryfall_updated_at TEXT
    )""")
    # A deck can LEFT JOIN this view by card_uuid. Never infer identity by name
    # or assign the rules from a custom card's underlying artwork.
    cursor.execute("""CREATE VIEW IF NOT EXISTS card_gameplay_by_printing AS
        SELECT c.card_uuid, p.scryfall_id, g.*, gc.category AS game_changer_category
        FROM chaos_cards c
        JOIN card_gameplay_printings p ON p.scryfall_id=c.scryfall_id
        JOIN card_gameplay g ON g.oracle_id=p.oracle_id
        LEFT JOIN card_game_changers gc ON gc.oracle_id=g.oracle_id
        WHERE NOT EXISTS (SELECT 1 FROM custom_cards x WHERE x.card_uuid=c.card_uuid)""")


def _json(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":")) if value is not None else None


def _category(flag, category):
    if flag is True and category in CATEGORIES:
        return category
    if (flag is False or flag is None) and category is None:
        return None
    raise ValueError("Incomplete or unrecognized Game Changer designation.")


def _atomic_data(path):
    """Retain rulings and face mana values, plus an independent check on the bulk list."""
    with path.open(encoding="utf-8-sig") as source:
        payload = json.load(source)
    cards = payload["data"]
    rulings, face_costs, changers, legal = {}, {}, {}, set()
    for versions in cards.values():
        for card in versions:
            oid = card["identifiers"].get("scryfallOracleId")
            category = _category(card.get("isGameChanger"), card.get("gameChangerCategory"))
            if not oid:
                if category:
                    raise ValueError("Game Changer has no Oracle ID in AtomicCards.")
                continue
            if category:
                if changers.setdefault(oid, category) != category:
                    raise ValueError("Conflicting Game Changer categories in AtomicCards.")
            if card["legalities"].get("commander") == "Legal":
                legal.add(oid)
            if card.get("rulings"):
                rulings[oid] = _json(card["rulings"])
            if card.get("faceName"):
                # Flip cards report a shared manaValue instead of faceManaValue.
                value = card.get("faceManaValue")
                if value is None and card.get("layout") == "flip":
                    value = card.get("manaValue")
                if value is not None:
                    face_costs[oid, card["faceName"]] = value
    if not legal or not changers:
        raise ValueError("Missing Commander legality or Game Changer data in AtomicCards.")
    return payload["meta"]["version"], rulings, face_costs, changers, legal


def _attributes(card, mana_value):
    # Stats can be expressions such as '*', '1+*' and 'X'. Preserve empty rules text.
    return (card["name"], card.get("type_line"), card.get("mana_cost"), mana_value,
            card.get("oracle_text"), card.get("power"), card.get("toughness"),
            card.get("loyalty"), card.get("defense"), _json(card.get("colors")))


def _catalog(records, rulings, face_costs, changers, legal, previous_changers):
    """Resolve printings directly, including the faces the image index skips."""
    printings, cards, faces, preferred = {}, {}, {}, {}
    paper, scryfall_legal = set(), set()
    for card in records:
        sid, oid = card["id"], card.get("oracle_id")
        if not sid or sid in printings:
            raise ValueError("Missing or duplicate Scryfall printing ID.")
        parts = card.get("card_faces") or []
        if not oid and card["layout"] == "reversible_card":
            # Reversible treatments carry the identity on the faces. Their normal
            # printing supplies the gameplay data, not the decorative reverse.
            identities = {f.get("oracle_id") for f in parts}
            if len(identities) == 1 and None not in identities:
                printings[sid] = identities.pop()
            continue
        if not oid:
            raise ValueError("Missing Oracle ID in the Scryfall catalog.")
        printings[sid] = oid
        category = _category(card.get("game_changer"), card.get("game_changer_category"))
        if category != changers.get(oid):
            raise ValueError(f"Game Changer lists disagree for {card['name']}.")
        if oid in previous_changers and not category and card.get("game_changer") is not False:
            raise ValueError(f"Missing Game Changer status for {card['name']}.")
        if "paper" in card["games"]:
            paper.add(oid)
        if card["legalities"]["commander"] == "legal":
            scryfall_legal.add(oid)
        # Reprints must not multiply faces or change the result with file order.
        rank = (card.get("lang") == "en", card.get("released_at", ""), sid)
        if oid in preferred and preferred[oid] >= rank:
            continue
        preferred[oid] = rank
        cards[oid] = (oid, card["layout"], *_attributes(card, card["cmc"]),
                      _json(card["color_identity"]), _json(card["keywords"]),
                      _json(card.get("produced_mana")), _json(card["legalities"]),
                      card["legalities"]["commander"], rulings.get(oid))
        faces[oid] = []
        for i, face in enumerate(parts):
            value = face.get("cmc", face_costs.get((oid, face["name"])))
            faces[oid].append((oid, i, *_attributes(face, value)))

    if not (changers.keys() | previous_changers.keys()) <= cards.keys():
        raise ValueError("A Game Changer is missing from the Scryfall catalog.")
    # The two releases can be a few days apart. Guard against truncated downloads,
    # without depending on a fixed card count or a particular set release.
    if len(legal & scryfall_legal) < 0.95 * max(len(legal), len(scryfall_legal)):
        raise ValueError("Insufficient Commander card overlap between the two downloads.")
    if any(oid not in cards for oid in printings.values()):
        raise ValueError("A reversible printing lacks a matching gameplay card.")
    return cards, faces, printings, paper


def _signature(paths):
    return [[stat.st_size, stat.st_mtime_ns] for stat in (path.stat() for path in paths)]


def _metadata(db, key):
    row = db.execute("SELECT metadata_value FROM import_metadata WHERE metadata_key=?", (key,)).fetchone()
    return row[0] if row else None


def refresh(atomic_path, bulk_path, read_cards, *, force=False):
    """Parse and validate local inputs before taking the main database write lock."""
    paths = Path(atomic_path), Path(bulk_path)
    signature = _signature(paths)
    with closing(get_db_connection()) as db:
        previous = json.loads(_metadata(db, SOURCE_KEY) or "{}")
        updated = _metadata(db, "scryfall_default_cards_updated_at")
        old = dict(db.execute("SELECT oracle_id, category FROM card_game_changers"))
        if (not force and previous.get("files") == signature and previous.get("scryfall_updated_at") == updated
                and previous.get("game_changers") == len(old) and old):
            return previous

    version, rulings, face_costs, changers, legal = _atomic_data(paths[0])
    cards, faces, printings, paper = _catalog(read_cards(paths[1]), rulings, face_costs, changers, legal, old)
    with closing(get_db_connection()) as db, db:
        db.execute("BEGIN IMMEDIATE")
        if _signature(paths) != signature or _metadata(db, "scryfall_default_cards_updated_at") != updated:
            raise ValueError("Card downloads changed while gameplay data was being read.")
        if json.loads(_metadata(db, SOURCE_KEY) or "{}") != previous:
            raise ValueError("Another gameplay import finished during this refresh.")
        count = db.execute("SELECT count(*) FROM card_gameplay").fetchone()[0]
        if len(cards) < count * 0.95:
            raise ValueError("Gameplay catalog unexpectedly shrank. Check the local downloads.")
        now = datetime.now(timezone.utc).isoformat()
        changes = [(oid, old.get(oid), changers.get(oid), now, version, updated)
                   for oid in sorted(old.keys() | changers.keys()) if old.get(oid) != changers.get(oid)]
        db.execute("DELETE FROM card_game_changers")
        db.execute("DELETE FROM card_gameplay_printings")
        db.execute("DELETE FROM card_gameplay_faces")
        db.execute("DELETE FROM card_gameplay")
        db.executemany("""INSERT INTO card_gameplay (
            oracle_id,layout,card_name,type_line,mana_cost,mana_value,oracle_text,
            power,toughness,loyalty,defense,colors_json,color_identity_json,keywords_json,
            produced_mana_json,legalities_json,commander_legality,rulings_json,has_paper_printing
        ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                       ((*row, int(oid in paper)) for oid, row in cards.items()))
        db.executemany("""INSERT INTO card_gameplay_faces VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
                       (row for group in faces.values() for row in group))
        db.executemany("INSERT INTO card_gameplay_printings VALUES (?,?)", printings.items())
        db.executemany("INSERT INTO card_game_changers VALUES (?,?)", changers.items())
        db.executemany("""INSERT INTO card_game_changer_history
            (oracle_id,previous_category,category,observed_at_utc,mtgjson_version,scryfall_updated_at)
            VALUES (?,?,?,?,?,?)""", changes)
        summary = dict(files=signature, imported_at=now, mtgjson_version=version,
                       scryfall_updated_at=updated, cards=len(cards), faces=sum(map(len, faces.values())),
                       printings=len(printings), game_changers=len(changers))
        db.execute("INSERT OR REPLACE INTO import_metadata (metadata_key,metadata_value) VALUES (?,?)",
                   (SOURCE_KEY, _json(summary)))
    return summary
