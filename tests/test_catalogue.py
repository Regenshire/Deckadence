"""Catalogue inventory, shared image namespaces and the shared print selection."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from uuid import uuid4

from flask import Flask

from db import catalogue, database, deckdb, upscalyingdb
from ui.catalogue import register_catalogue_routes, selected_cards


class CatalogueTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name)
        for key, value in {
            "DATABASE_PATH": str(root / "cards.db"),
            "RUNTIME_BASE_DIR": str(root),
            "ALTERNATE_SOURCE_DIR": str(root / "art"),
        }.items():
            patcher = patch.object(database, key, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        database.initialize_database()
        deckdb.ensure_deck_schema.cache_clear()
        self.addCleanup(deckdb.ensure_deck_schema.cache_clear)
        deckdb.ensure_deck_schema()
        catalogue.ensure_schema()
        catalogue.ensure_schema()
        self.db = database.get_db_connection()
        self.addCleanup(self.db.close)
        with self.db:
            self.db.execute("INSERT INTO decks(deck_id,deck_name,created_at_utc) VALUES (7,'Test','now')")
            self.db.executemany("INSERT INTO chaos_cards(card_uuid,set_code,card_name) VALUES (?,?,?)",
                                [("one", "AAA", "Sol Ring"), ("two", "BBB", "Sol Ring"),
                                 ("other", "BBB", "Forest")])
        self.key = uuid4().hex
        self.card = dict(id=self.key, uid="one", qty=3, status=0, binder=0, finish=1,
                         tags=["Staples"], assign={"7": 1})
        self.rev = 0
        self.app = Flask(__name__)
        self.services = {}
        register_catalogue_routes(self.app, self.services)
        self.client = self.app.test_client()

    def change(self, changes):
        result = catalogue.change({"changes": changes, "revision": self.rev, "binders": [{"name": "Binder"}]})
        self.rev = result["revision"]
        return result

    def owner(self, key):
        return database.AlternateImageRepository.for_owner(self.db, "catalogue", key)

    def test_catalogue_search_uses_available_printings_and_status(self):
        with patch.object(upscalyingdb, "UPSCALED_SCRYFALL_DIR", str(Path(database.DATABASE_PATH).parent / "images")):
            upscalyingdb.ensure_upscaling_schema()
        other, proxy, wish = (uuid4().hex for _ in range(3))
        self.change({
            self.key: self.card,
            other: dict(self.card, id=other, assign={}),
            proxy: dict(self.card, id=proxy, uid="two", status=1, assign={}),
            wish: dict(self.card, id=wish, uid="other", status=2, binder=-1, assign={}),
        })

        def matches(status, **options):
            rows, count = database.search_chaos_cards_for_custom_draft_set(
                "__DECKBUILDER__", catalogue_status=status, **options)
            self.assertEqual(count, len(rows))
            self.assertEqual(count, len({r["card_uuid"] for r in rows}))
            return {r["card_uuid"] for r in rows}

        self.assertEqual(matches("available"), {"one", "two"})
        self.assertEqual(matches("owned"), {"one"})
        kept = self.client.post("/card-catalogue/match-printings", json={
            "card_uuids": ["one", "two", "other", "missing"], "catalogue_status": "owned"})
        self.assertEqual(kept.json["card_uuids"], ["one"])
        self.assertEqual(matches("proxy", exact_card_name="Sol Ring"), {"two"})
        self.assertEqual(matches("wish"), {"other"})
        self.assertEqual(matches("all"), {"one", "two", "other"})
        self.assertFalse(matches("invalid"))
        self.assertFalse(matches("owned", multiple_printings_filter="only"))
        self.assertEqual(matches("available", multiple_printings_filter="only"), {"one", "two"})
        self.change({other: None, self.key: dict(self.card, qty=1)})
        self.assertEqual(matches("available"), {"two"})
        self.assertEqual(matches("", search_text="Sol Ring"), {"one", "two"})
        catalogue.change(dict(revision=self.rev, binders=[dict(name="Binder", includeInUpgrades=False)], changes={}))
        self.assertFalse(matches("available"))
        self.assertEqual(matches("all"), {"other"})

    def test_catalogue_import_and_direct_add_resolve_only_eligible_printings(self):
        self.change({self.key: self.card})
        item = dict(card_name="Sol Ring")
        for status, expected in (("owned", ["one"]), ("available", ["one"]), ("proxy", [])):
            rows = database.search_chaos_cards_for_custom_draft_import_list(
                "__DECKBUILDER__", [item], catalogue_status=status)
            self.assertEqual([r["card_uuid"] for r in rows], expected)
            row = database.resolve_most_recent_chaos_card_printing_for_import_item(item, catalogue_status=status)
            self.assertEqual([row["card_uuid"]] if row else [], expected)
        self.assertIsNone(database.resolve_most_recent_chaos_card_printing_for_import_item(
            dict(item, set_code="BBB"), catalogue_status="available"))

    def test_add_all_results_resolves_latest_across_pages_without_saving(self):
        pages = []

        def search(set_code, query, page, page_size):
            pages.append((set_code, query, page, page_size))
            if page == 1:
                return [dict(card_name="Sol Ring", card_uuid="one", release_date="2021-01-01")] * 1000, 1002
            return [dict(card_name="Sol Ring", card_uuid="two", release_date="2025-01-01"),
                    dict(card_name="Forest", card_uuid="other", release_date="2010-01-01")], 1002

        self.services["card_library_search_page"] = search
        self.change({self.key: self.card})
        before = catalogue.snapshot()
        response = self.client.post("/card-catalogue/search/recent?q=Test")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json["matches"], [{"card_uuid": "two"}, {"card_uuid": "other"}])
        self.assertEqual([item[1:] for item in pages], [("Test", 1, 1000), ("Test", 2, 1000)])
        self.assertEqual(catalogue.snapshot(), before)

    def test_import_resolves_quantities_and_rejects_unrelated_printing(self):
        self.services.update(
            read_import_text_from_request=lambda: "3 Sol Ring\n1 Missing",
            parse_custom_draft_bulk_import_text=lambda _: [
                {"card_name": "Sol Ring", "quantity": 3}, {"card_name": "Missing"}],
            parse_custom_draft_bulk_import_quantity=int)
        with patch("ui.catalogue.resolve_most_recent_chaos_card_printing_for_import_item",
                   side_effect=[{"card_name": "Sol Ring", "card_uuid": "two"},
                                {"card_name": "Forest", "card_uuid": "other"}]):
            response = self.client.post("/card-catalogue/import-list/recent", data={"import_text": "list"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json["matches"], [{"card_uuid": "two", "quantity": 3}])
        self.assertEqual(response.json["unmatched"], ["Missing"])
        self.assertEqual(catalogue.snapshot()["rows"], [])

    def test_shared_search_preview_and_origin_guards(self):
        self.services["card_library_import_list_response"] = lambda: {"ok": True, "results": ["example"]}
        route = "/card-catalogue/import-list"
        self.assertEqual(self.client.post(route, data={"import_text": "test"}).json["results"], ["example"])
        for suffix in ("/import-list", "/import-list/recent", "/search/recent"):
            response = self.client.post("/card-catalogue" + suffix, headers={"Sec-Fetch-Site": "cross-site"})
            self.assertEqual(response.status_code, 403)
        self.assertEqual(self.client.post("/card-catalogue/change", data={"revision": "0"}).status_code, 400)

    def test_inventory_printing_and_assignment(self):
        self.change({self.key: self.card})
        with self.assertRaises(ValueError):
            catalogue.change_printing(self.key, self.rev, "other")
        response = self.client.post(f"/card-catalogue/{self.key}/printing?revision={self.rev}",
                                    json={"card_uuid": "two"})
        self.assertTrue(response.json["ok"])
        state = catalogue.snapshot()
        row, = state["rows"]
        self.assertEqual(row[1:7], ["two", 3, 0, 1, 0, ["Staples"]])
        self.assertEqual(row[-1], {"7": 1})
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM deck_cards").fetchone()[0], 0)
        with self.db:
            self.db.execute("UPDATE decks SET status='archived' WHERE deck_id=7")
        self.assertEqual(catalogue.snapshot()["rows"][0][-1], {})

    def test_migration_keeps_copies_and_assignments_without_availability_flags(self):
        second = uuid4().hex
        self.change({self.key: self.card, second: dict(self.card, id=second, status=1, assign={})})
        original = catalogue.snapshot()
        scope = self.owner(second).context.scope_id
        with self.db:
            self.db.execute("ALTER TABLE catalogue_entries ADD COLUMN upgrade INTEGER NOT NULL DEFAULT 0")
            self.db.execute("UPDATE catalogue_entries SET upgrade=1 WHERE entry_id=?", (second,))
            self.db.execute("UPDATE catalogue_state SET binders=?", (json.dumps(["Binder"]),))
        catalogue.ensure_schema()
        catalogue.ensure_schema()
        current = catalogue.snapshot()
        self.assertEqual(current["revision"], self.rev + 1)
        self.assertEqual(current["rows"], original["rows"])
        self.assertEqual(current["binders"], [{"name": "Binder", "includeInUpgrades": True}])
        self.assertEqual(scope, self.owner(second).context.scope_id)
        columns = {r[1] for r in self.db.execute("PRAGMA table_info(catalogue_entries)")}
        self.assertNotIn("upgrade", columns)
        with self.assertRaises(catalogue.StaleCatalogue):
            self.change({self.key: None})

    def test_excluding_binder_does_not_edit_its_cards(self):
        self.change({self.key: self.card})
        original = catalogue.snapshot()
        self.assertTrue(original["binders"][0]["includeInUpgrades"])
        data = dict(changes={}, revision=self.rev,
                    binders=[{"name": "Binder", "includeInUpgrades": False}])
        self.assertEqual(self.client.post("/card-catalogue/change", json=data).status_code, 200)
        current = catalogue.snapshot()
        self.assertFalse(current["binders"][0]["includeInUpgrades"])
        self.assertEqual(current["rows"], original["rows"])
        data["revision"] = current["revision"]
        data["binders"][0]["includeInUpgrades"] = "false"
        self.assertEqual(self.client.post("/card-catalogue/change", json=data).status_code, 400)
        self.assertEqual(catalogue.snapshot(), current)

    def test_invalid_bulk_edits_are_atomic(self):
        self.change({self.key: self.card})
        for edit in ({"assign": {"7": 4}}, {"assign": {"9": 1}}, {"qty": 0},
                     {"status": 2}, {"binder": 1}, {"uid": "other"}, {"tags": ["foo", "Foo"]}):
            with self.subTest(edit=edit), self.assertRaises(ValueError):
                other_key = uuid4().hex
                self.change({other_key: dict(self.card, id=other_key), self.key: dict(self.card, **edit)})
        self.assertEqual(len(catalogue.snapshot()["rows"]), 1)
        self.assertEqual(catalogue.snapshot()["revision"], 1)

    def test_isolation_split_and_undo(self):
        proxy, split = uuid4().hex, uuid4().hex
        self.change({self.key: self.card, proxy: dict(self.card, id=proxy, status=1, assign={})})
        with self.db:
            self.owner(proxy).insert(dict(source_name="Proxy", source_type="uploaded_file",
                                         card_uuid="one", created_at_utc="now"))
        self.assertFalse(self.owner(self.key).list_for_card("one"))
        self.assertFalse(database.AlternateImageRepository(self.db).list_for_card("one"))
        entry = dict(self.card, id=split, status=1, assign={}, qty=1, splitFrom=proxy)
        self.change({split: entry, proxy: dict(self.card, id=proxy, status=1, qty=2, assign={})})
        self.assertEqual(len(self.owner(split).list_for_card("one")), 1)
        scope = self.owner(split).context.scope_id
        self.assertNotEqual(scope, self.owner(proxy).context.scope_id)
        self.change({split: None})
        with self.assertRaises(LookupError):
            self.owner(split)
        self.assertIn(scope, database.IsolationStorage._owned_scopes(self.db))
        self.change({split: entry})
        self.assertEqual(scope, self.owner(split).context.scope_id)
        self.assertEqual(len(self.owner(split).list_for_card("one")), 1)

    def test_pdf_and_preview_preserve_all_fourteen_entries_in_order(self):
        entries = [dict(self.card, id=uuid4().hex, status=i % 3, qty=2, assign={},
                        binder=-1, finish=i % 3) for i in range(14)]
        self.change({e["id"]: e for e in entries})
        ids = [e["id"] for e in reversed(entries)]
        form = {"catalogue_ids": json.dumps(ids), "catalogue_revision": self.rev}
        capture = []
        self.services.update(set_request_print_export_overrides_from_form=lambda *a, **kw: None,
                             build_chaos_pack_pdf=lambda cards, *_a, **_k: capture.extend(cards) or b"pdf",
                             build_inline_pdf_response=lambda stream, name: stream)
        response = self.client.post("/card-catalogue/print", data=form)
        self.assertEqual(response.data, b"pdf")
        self.assertEqual([c["image_scope_id"] for c in capture],
                         [self.owner(key).context.scope_id for key in ids])
        with self.app.test_request_context(method="POST", data=form):
            self.assertEqual(selected_cards(), capture)
        with self.app.test_request_context(method="POST", data=dict(form, catalogue_quantities="1")):
            full = selected_cards()
            self.assertEqual(len(full), 28)
            self.assertEqual(full[::2], capture)
        self.assertTrue(capture[0]["sheet_is_foil"])
        self.assertFalse(capture[-1]["sheet_is_foil"])

    def test_missing_duplicate_or_stale_entries_do_not_print(self):
        self.change({self.key: self.card})
        for ids, rev in [([], self.rev), ([self.key] * 2, self.rev), ([uuid4().hex], self.rev),
                         ([self.key], 0)]:
            with self.assertRaises(ValueError):
                catalogue.print_selection(ids, rev, False)

    def test_conflict_and_cross_site_write_no_changes(self):
        self.change({self.key: self.card})
        route = "/card-catalogue/change"
        data = dict(changes={self.key: None}, revision=0, binders=[{"name": "Binder"}])
        self.assertEqual(self.client.post(route, json=data).status_code, 409)
        data["revision"] = self.rev
        self.assertEqual(self.client.post(route, json=data,
                                          headers={"Origin": "https://example.com"}).status_code, 403)
        self.assertEqual(len(catalogue.snapshot()["rows"]), 1)
