"""Match a source inside its destination, then apply a complete, resolved import."""
from contextlib import closing
from dataclasses import astuple

from db.database import get_db_connection
from db.deckdb import normalize_deck_format
from external_decks.importer import ExternalDeckImporter
from . import library, lists


def linked_deck(deck_id):
    """A direct sync must only ever target the chosen local deck and its saved source."""
    with closing(get_db_connection()) as db:
        row = db.execute("""SELECT d.deck_id, s.external_id, i.signature, i.strategy, i.plan
            FROM decks d JOIN deck_external_sources s USING(deck_id)
            LEFT JOIN deck_commander_imports i USING(deck_id)
            WHERE d.deck_id=? AND d.status='active' AND d.deck_format='Commander'
              AND s.provider='moxfield' AND s.external_id<>''""", (deck_id,)).fetchone()
    if not row:
        raise ValueError("This Commander deck has no active Moxfield link.")
    return row


def match(db, summary, lid):
    # A rename does not change Moxfield identity. Text lists have only the supplied title.
    field = "s.external_id=?" if summary.provider == "moxfield" else "d.deck_name=? COLLATE NOCASE"
    identity = summary.external_id if summary.provider == "moxfield" else summary.name
    rows = db.execute(f"""SELECT d.deck_id, i.signature,i.strategy,i.plan,
            EXISTS(SELECT 1 FROM deck_commander_list_items m
                   WHERE m.deck_id=d.deck_id AND m.commander_list_id=?) AS in_list
        FROM deck_external_sources s JOIN decks d USING(deck_id)
        LEFT JOIN deck_commander_imports i USING(deck_id)
        WHERE s.provider=? AND {field} AND d.status='active'
        AND (? IS NULL OR in_list OR NOT EXISTS(
            SELECT 1 FROM deck_commander_list_items m WHERE m.deck_id=d.deck_id))
        ORDER BY in_list DESC,d.deck_id LIMIT 2""", (lid, summary.provider, identity, lid)).fetchall()
    if len(rows) > 1 and rows[0]["in_list"] == rows[1]["in_list"]:
        raise ValueError("More than one deck matches this source. Choose a list containing just the intended deck.")
    return rows[0] if rows else None


def save(external, lid, *, owner=None, modified=None, strategy="", plan="", sync_id=None):
    summary = external.summary
    fmt = normalize_deck_format(summary.format, fallback="Eternal")
    if sync_id is not None:
        # The user may have relinked the deck while the download was in progress.
        previous = linked_deck(sync_id)
        if summary.provider != "moxfield" or previous["external_id"] != summary.external_id:
            raise ValueError("The Moxfield link changed during sync. Reload the deck and try again.")
    else:
        with closing(get_db_connection()) as db:
            previous = match(db, summary, lid)
    signature = library.digest([summary.provider, summary.external_id if summary.provider == "moxfield" else "",
                                summary.name, summary.format, strategy, plan,
                                sorted(astuple(c) for c in external.cards
                                       if c.board in ExternalDeckImporter.IMPORTABLE_BOARDS)])
    if previous and previous["signature"] == signature:
        with closing(get_db_connection()) as db, db:
            lists.remember(db, lid, previous["deck_id"], owner)
        return previous["deck_id"], "unchanged"

    # Both paths resolve every card before opening a write transaction. A missing
    # printing must never leave an existing deck partially replaced.
    importer = ExternalDeckImporter()
    if previous:
        result = importer.apply_to_existing_deck(previous["deck_id"], external, mode="overwrite")
    else:
        result = importer.import_deck(external, deck_format=fmt)
    if not result["ok"]:
        missing = [c["card_name"] for c in result.get("unresolved_cards", [])]
        raise ValueError(result["message"] + (" " + ", ".join(missing[:5]) if missing else ""))

    deck_id = result["deck_id"]
    with closing(get_db_connection()) as db, db:
        db.execute("BEGIN IMMEDIATE")
        if previous:
            db.execute("UPDATE decks SET deck_name=?,deck_format=? WHERE deck_id=?", (summary.name, fmt, deck_id))
        lists.remember(db, lid, deck_id, owner)
        library.deck_data(db, deck_id, imported=dict(modified=modified, strategy=strategy, plan=plan,
            previous_strategy=previous and previous["strategy"], previous_plan=previous and previous["plan"]))
        db.execute("""INSERT INTO deck_commander_imports(deck_id,signature,strategy,plan)
                      VALUES(?,?,?,?) ON CONFLICT(deck_id) DO UPDATE SET signature=excluded.signature,
                      strategy=excluded.strategy,plan=excluded.plan""", (deck_id, signature, strategy, plan))
    return deck_id, "updated" if previous else "created"
