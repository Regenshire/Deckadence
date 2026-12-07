"""MPCFill works without plugin installation and retains existing user data."""
from contextlib import closing, nullcontext
from functools import wraps
from pathlib import Path
import sqlite3
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from flask import Flask, jsonify, render_template
from PIL import Image

from plugin_system import manager, mpcfill, mpcfill_adapter
from plugin_system.catalog import PLUGIN_CATALOG
from plugin_system.mpcfill_batch import register_mpcfill_batch_routes


ROOT = Path(__file__).resolve().parents[1]
BASE = "/plugins/mpcfill-browser"


class BuiltinMpcFillTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.patch(mpcfill, "CACHE_ROOT", self.root / "data/cache/mpcfill")
        self.patch(manager, "PLUGIN_ROOT_DIR", str(self.root / "plugins"))
        # Neither browser nor batch operations may consult plugin readiness.
        for name in ("get_plugin_status", "run_plugin_json", "get_plugin_runtime_context"):
            self.patch(manager, name, side_effect=AssertionError("MPCFill must not use Plugin Manager"))
        self.api = self.patch(mpcfill_adapter, "api", side_effect=self.api_response)
        self.download = self.patch(mpcfill_adapter, "download", side_effect=self.download_image)
        self.app = Flask(__name__, template_folder=str(ROOT / "templates"))
        self.app.config.update(TESTING=True, SECRET_KEY="mpcfill-regression-test")
        mpcfill.register_mpcfill_routes(self.app)
        self.client = self.app.test_client()
        self.card = dict(identifier="public_image_123", name="Test Card", sourceId=1,
                         sourceName="Test Creator", dpi=1200, language="EN", tags=["Borderless"],
                         dateModified="2026-01-01", size=1024, extension="png")

    def patch(self, target, name, *args, **kwargs):
        patcher = patch.object(target, name, *args, **kwargs)
        result = patcher.start()
        self.addCleanup(patcher.stop)
        return result

    def api_response(self, client, path, payload=None):
        return {
            "2/sources/": {"results": {"1": {"pk": 1, "name": "Test Creator"}}},
            "2/languages/": {"languages": [{"code": "EN", "name": "English"}]},
            "2/editorSearch/": {"results": {"test card": {"CARD": [self.card["identifier"]]}}},
            "2/cards/": {"results": {self.card["identifier"]: self.card}},
            "2/tags/": {"tags": [{"name": "Borderless", "children": []}]},
        }[path]

    def download_image(self, client, payload):
        target = Path(payload["destination"])
        target.parent.mkdir(parents=True, exist_ok=True)
        Image.new("RGB", (10, 14), "blue").save(target, format="PNG")
        return {"ok": True}

    def search(self, **options):
        response = self.client.post(BASE + "/search", json={"query": "Test Card", **options})
        self.assertEqual(response.status_code, 200, response.json)
        self.assertTrue(response.json["ok"])
        return response.json

    def test_fresh_install_can_browse_prepare_and_save_without_plugins(self):
        key = self.search()["cards"][0]["key"]
        options = self.client.get(BASE + "/options")
        self.assertEqual(options.status_code, 200)
        self.assertEqual(options.json["tags"], ["Borderless"])
        self.assertEqual(self.client.post(BASE + f"/images/{key}/prepare").status_code, 200)
        with self.client.get(BASE + f"/images/{key}/original") as image:
            self.assertEqual(image.status_code, 200)
            self.assertEqual(image.mimetype, "image/png")
        saved = self.client.post(BASE + "/saved", json={"key": key, "saved": True})
        self.assertEqual(saved.json["saved"], [key])
        favorites = self.client.post(BASE + "/favorites", json={"id": "1", "favorite": True})
        self.assertEqual(favorites.json["favorites"], [{"id": "1", "name": "Test Creator"}])
        self.assertFalse((self.root / "plugins").exists())

    def test_upgrade_keeps_cached_artwork_and_favorites_with_stale_plugin_files(self):
        record = mpcfill.store_record(self.card)
        key = record["key"]
        # Seed the on-disk formats used by the former optional plugin.
        with closing(mpcfill.saved_connection()) as conn, conn:
            conn.execute("INSERT INTO saved VALUES (?, ?)", (key, 1))
            conn.execute("INSERT INTO favorite_creators VALUES (?, ?)", ("1", "Test Creator"))
        self.download_image(None, {"destination": mpcfill.CACHE_ROOT / "images" / key / "original"})
        old_plugin = self.root / "plugins/mpcfill-browser"
        old_plugin.mkdir(parents=True)
        (old_plugin / "deckadence-plugin.json").write_text('{"version": "1.0.0"}', encoding="utf-8")
        self.api.side_effect = RuntimeError("Offline")
        self.download.side_effect = AssertionError("Cached original must not download again")
        self.assertEqual(self.client.get(BASE + "/saved").json["saved"], [key])
        self.assertEqual(self.client.get(BASE + "/favorites").json["favorites"][0]["id"], "1")
        self.assertEqual(self.client.post(BASE + f"/images/{key}/prepare").status_code, 200)
        self.assertNotIn("mpcfill-browser", PLUGIN_CATALOG)

    def test_cached_search_remains_available_offline(self):
        original = self.search()
        self.api.side_effect = RuntimeError("Offline")
        cached = self.search(refresh=True)
        self.assertEqual(cached["cards"], original["cards"])
        self.assertTrue(cached["stale"])

    def test_browser_and_batch_modal_render_without_a_plugin_status(self):
        with self.app.test_request_context():
            html = render_template("_alternate_image_modal.html")
        for element in ('id="alternateImageMpcFillButton"', 'id="mpcfillBrowser"', 'id="mpcfillBatch"'):
            self.assertIn(element, html)

    def test_invalid_requests_are_still_rejected(self):
        self.assertEqual(self.client.post(BASE + "/search", json={"query": ""}).status_code, 400)
        self.assertEqual(self.client.post(BASE + "/images/not-a-cache-key/prepare").status_code, 400)
        self.assertEqual(self.client.post(BASE + "/favorites", json={"favorite": "yes"}).status_code, 400)
        self.api.assert_not_called()

    def test_batch_review_and_apply_work_without_plugin_installation(self):
        database = self.root / "cards.db"

        def connect():
            conn = sqlite3.connect(database)
            conn.row_factory = sqlite3.Row
            return conn

        with closing(connect()) as conn, conn:
            conn.execute("CREATE TABLE chaos_cards (card_uuid TEXT, card_name TEXT, type_line TEXT, is_dual_faced INTEGER)")
            conn.execute("INSERT INTO chaos_cards VALUES ('test-card', 'Test Card', 'Creature', 0)")
        applied = []

        class Editor:
            def __init__(self, kind, owner_id):
                self.owner_kind, self.owner_id = kind, owner_id

            def repository(self, conn):
                return SimpleNamespace(context=SimpleNamespace(scope_id="test-scope"),
                                       find_enabled=lambda card, face: None,
                                       list_for_card=lambda uuid: applied)

            def add_from_form(self, uuid, form):
                mpcfill.image_path(form["mpcfill_key"], "original", download=False)
                applied.append({"notes": "MPCFill batch: " + form["mpcfill_batch_id"]})

            def payload(self, uuid):
                return {"ok": True}

        def api_route(function):
            @wraps(function)
            def wrapped(*args, **kwargs):
                try:
                    return function(*args, **kwargs)
                except (ValueError, LookupError) as exc:
                    return jsonify(ok=False, message=str(exc)), 400
            return wrapped

        register_mpcfill_batch_routes(self.app, Editor, connect, nullcontext, lambda *args: 7, api_route)
        owner = {"kind": "deck", "id": "test-deck"}
        context = self.client.post(BASE + "/batch/context", json={"owner": owner})
        self.assertEqual(context.status_code, 200, context.json)
        matches = self.client.post(BASE + "/batch/match", json={"owner": owner, "scope": context.json["scope"],
                                   "card_uuid": "test-card", "criteria": {}})
        self.assertEqual(matches.status_code, 200, matches.json)
        row = matches.json["rows"][0]
        self.assertEqual(row["status"], "ready")
        self.download.assert_not_called()
        result = self.client.post(BASE + "/batch/apply", json={"ticket": row["ticket"]})
        self.assertEqual(result.status_code, 200, result.json)
        self.assertEqual(len(applied), 1)
        retry = self.client.post(BASE + "/batch/apply", json={"ticket": row["ticket"]})
        self.assertTrue(retry.json["already_applied"])
        self.assertEqual(len(applied), 1)


if __name__ == "__main__":
    unittest.main()
