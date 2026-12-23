"""Offline tests for the optional Commander gameplay catalog."""
from contextlib import closing
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from db import database, gameplay


def read_cards(path):
    with path.open(encoding="utf-8") as stream:
        yield from map(json.loads, stream)


def printing(oid, sid, category=None, **values):
    row = dict(oracle_id=oid, id=sid, layout="normal", name="Sample", lang="en", games=["paper"],
               color_identity=["G"], legalities={"commander": "legal"}, cmc=2,
               mana_cost="{1}{G}", type_line="Creature", oracle_text="", keywords=[],
               game_changer=bool(category), game_changer_category=category)
    return dict(row, **values)


def atomic(oid, category=None, **values):
    return dict(identifiers={"scryfallOracleId": oid}, legalities={"commander": "Legal"},
                isGameChanger=bool(category), gameChangerCategory=category, **values)


class GameplayTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        for key, value in {"DATABASE_PATH": root/"cards.db", "RUNTIME_BASE_DIR": root,
                           "ALTERNATE_SOURCE_DIR": root/"art"}.items():
            p = patch.object(database, key, str(value))
            p.start()
            self.addCleanup(p.stop)
        database.initialize_database()
        self.atomic = root/"AtomicCards.json"
        self.bulk = root/"default-cards.jsonl"
        self.data = {"A": [atomic("a", "advantage")], "B": [atomic("b")]}
        self.rows = [printing("a", "a1", "advantage"), printing("b", "b1")]

    def save(self):
        self.atomic.write_text(json.dumps(dict(meta={"version": "test"}, data=self.data)), encoding="utf-8")
        self.bulk.write_text("".join(json.dumps(row)+"\n" for row in self.rows), encoding="utf-8")

    def refresh(self):
        self.save()
        return gameplay.refresh(self.atomic, self.bulk, read_cards, force=True)

    def snapshot(self):
        with closing(database.get_db_connection()) as db:
            return {name: [tuple(row) for row in db.execute(f"SELECT * FROM {name} ORDER BY rowid")]
                    for name in ("card_gameplay", "card_gameplay_printings", "card_gameplay_faces",
                                 "card_game_changers", "card_game_changer_history", "import_metadata")}

    def test_identity_faces_reprints_and_custom_art(self):
        self.data["A"] = [atomic("a", "advantage", faceName="Front", faceManaValue=2,
                                 rulings=[dict(date="2024-01-01", text="Example ruling")]),
                          atomic("a", "advantage", faceName="Back", faceManaValue=0)]
        sides = [dict(name="Front", mana_cost="{1}{G}", oracle_text="Draw.", type_line="Creature",
                      power="*", toughness="1+*", colors=["G"]),
                 dict(name="Back", mana_cost="", oracle_text="Add mana.", type_line="Land")]
        self.rows[0].update(card_faces=sides, layout="modal_dfc", oracle_text=None, keywords=["Trample"],
                            produced_mana=["G"], games=["mtgo"])
        self.rows.extend([dict(self.rows[0], id="a2", lang="fr", games=["paper"], name="Reprint"),
                          dict(id="b2", layout="reversible_card", card_faces=[dict(oracle_id="b")]*2)])
        with closing(database.get_db_connection()) as db, db:
            db.executemany("""INSERT INTO chaos_cards(card_uuid,set_code,card_name,scryfall_id)
                              VALUES (?,'TST','Same name',?)""",
                           [("one","a1"),("two","a2"),("three","b2"),("unknown","x"),("custom","a1")])
            db.execute("""INSERT INTO custom_cards(card_uuid,source_type,local_image_path,created_at_utc)
                          VALUES ('custom','local','image','2026')""")
        result = self.refresh()
        self.assertEqual((result["cards"], result["printings"], result["faces"]), (2,4,2))
        database.initialize_database()
        with closing(database.get_db_connection()) as db:
            row = db.execute("SELECT * FROM card_gameplay WHERE oracle_id='a'").fetchone()
            self.assertEqual((row["card_name"],row["has_paper_printing"],row["commander_legality"]), ("Sample",1,"legal"))
            self.assertEqual(json.loads(row["rulings_json"])[0]["text"], "Example ruling")
            self.assertEqual(json.loads(row["produced_mana_json"]), ["G"])
            self.assertEqual(json.loads(row["keywords_json"]), ["Trample"])
            self.assertEqual(db.execute("SELECT oracle_text FROM card_gameplay WHERE oracle_id='b'").fetchone()[0],"")
            faces = db.execute("SELECT * FROM card_gameplay_faces ORDER BY face_index").fetchall()
            self.assertEqual([(r["face_name"],r["mana_value"]) for r in faces], [("Front",2),("Back",0)])
            self.assertEqual((faces[0]["power"],faces[0]["toughness"]), ("*","1+*"))
            matches = db.execute("SELECT card_uuid,oracle_id,game_changer_category FROM card_gameplay_by_printing")
            self.assertCountEqual([tuple(r) for r in matches], [("one","a","advantage"),("two","a","advantage"),("three","b",None)])
            self.assertFalse(db.execute("PRAGMA foreign_key_check(card_gameplay_faces)").fetchall())
            self.assertEqual(db.execute("SELECT count(*) FROM chaos_cards").fetchone()[0],5)

    def test_flip_mana_and_unchanged_startup(self):
        self.data["B"] = [atomic("b", layout="flip", faceName=n, manaValue=3) for n in ("Front","Back")]
        self.rows[1].update(layout="flip",card_faces=[dict(name=n,oracle_text="") for n in ("Front","Back")])
        first = self.refresh()
        self.assertEqual([r[5] for r in self.snapshot()["card_gameplay_faces"]], [3,3])
        self.assertEqual(gameplay.refresh(self.atomic,self.bulk,lambda _: self.fail("Unnecessary parse")),first)

    def test_history_only_for_membership_and_category_changes(self):
        self.refresh()
        self.data["A"] = [atomic("a","fastmana")]
        self.data["B"] = [atomic("b","tutor")]
        self.rows = [printing("a","a1","fastmana"), printing("b","b1","tutor")]
        self.refresh()
        self.data["B"] = [atomic("b")]
        self.rows[1] = printing("b","b1")
        self.refresh()
        self.refresh()
        state = self.snapshot()
        self.assertEqual(state["card_game_changers"], [("a","fastmana")])
        self.assertEqual([r[1:4] for r in state["card_game_changer_history"]],
                         [("a",None,"advantage"),("a","advantage","fastmana"),("b",None,"tutor"),("b","tutor",None)])

    def test_incomplete_or_disagreeing_sources_preserve_previous_snapshot(self):
        self.refresh()
        before = self.snapshot()
        for rows in ([], [self.rows[0]], [self.rows[1]], [*self.rows,self.rows[0]],
                     [printing("a","a1","combo"), self.rows[1]],
                     [dict(self.rows[0], game_changer_category=None), self.rows[1]]):
            self.bulk.write_text("".join(json.dumps(c)+"\n" for c in rows), encoding="utf-8")
            with self.assertRaises(ValueError):
                gameplay.refresh(self.atomic,self.bulk,read_cards,force=True)
            self.assertEqual(self.snapshot(), before)
        self.bulk.write_text("{invalid", encoding="utf-8")
        with self.assertRaises(ValueError):
            gameplay.refresh(self.atomic,self.bulk,read_cards)
        self.assertEqual(self.snapshot(), before)

    def test_failed_write_rolls_back_catalog_history_and_metadata(self):
        self.refresh()
        before = self.snapshot()
        with closing(database.get_db_connection()) as db, db:
            db.execute("""CREATE TRIGGER refuse_history BEFORE INSERT ON card_game_changer_history
                          BEGIN SELECT RAISE(ABORT, 'Simulated failure'); END""")
        self.data["B"] = [atomic("b","disruption")]
        self.rows[1] = printing("b","b2","disruption")
        with self.assertRaisesRegex(sqlite3.IntegrityError, "Simulated failure"):
            self.refresh()
        self.assertEqual(self.snapshot(), before)
