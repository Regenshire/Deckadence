"""Custom print run copies must remain independent and preserve print output."""
import json
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

from flask import Flask

from db import database, print_packages
from ui.print_packages import register_print_package_routes


class PrintRunCopyTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        for key, value in {
            'DATABASE_PATH': str(self.root / 'cards.db'),
            'RUNTIME_BASE_DIR': str(self.root),
            'ALTERNATE_SOURCE_DIR': str(self.root / 'art'),
        }.items():
            patcher = patch.object(database, key, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        database.initialize_database()
        self.source = print_packages.create_package('Friday upgrades')
        with closing(database.get_db_connection()) as conn, conn:
            for order, foil, finish in [(1, 0, ''), (2, 1, 'surge'), (3, 0, '')]:
                conn.execute('''INSERT INTO print_package_cards
                    (package_id,card_order,card_uuid,card_json,sheet_is_foil,foil_type)
                    VALUES (?,?,?,?,?,?)''', (self.source, order, 'card-a', json.dumps({
                        'card_uuid': 'card-a', 'card_name': 'Test card', 'set_code': 'TST',
                        'collector_number': '17', 'is_dual_faced': 1,
                        'image_url': 'saved-art', 'extra_metadata': {'back': 'saved-back'},
                    }), foil, finish))
        app = Flask(__name__)
        app.testing = True
        register_print_package_routes(app, {})
        self.client = app.test_client()

    def copy(self):
        response = self.client.post(f'/print-packages/{self.source}/copy')
        self.assertEqual(response.status_code, 200, response.json)
        self.assertEqual(response.json['view_url'], f"/print-packages/{response.json['package_id']}")
        return response.json['package_id']

    def rows(self, package_id):
        with closing(database.get_db_connection()) as conn:
            return [tuple(row) for row in conn.execute('''SELECT card_order,card_uuid,
                card_json,sheet_is_foil,foil_type FROM print_package_cards
                WHERE package_id=? ORDER BY card_order,print_package_card_id''', (package_id,))]

    def isolate(self):
        scope = uuid4().hex
        art = self.root / 'art' / 'isolation' / scope / 'original.png'
        art.parent.mkdir(parents=True)
        art.write_bytes(b'original artwork')
        with closing(database.get_db_connection()) as conn, conn:
            conn.execute('INSERT INTO alternate_image_scopes VALUES (?,1,?,?)', (scope, 'now', 'now'))
            conn.execute('UPDATE print_packages SET alternate_image_scope_id=? WHERE package_id=?',
                         (scope, self.source))
            conn.execute('''INSERT INTO alternate_image_isolation
                (image_scope_id,source_name,source_type,card_uuid,local_image_path,created_at_utc)
                VALUES (?,?,?,?,?,?)''', (scope, 'Selected artwork', 'upload', 'card-a', str(art), 'now'))
            conn.execute('INSERT INTO card_spot_foil VALUES (?,?,?,?,?,?)',
                         (scope, 'card-a', 'front', 'revision', '{"foil":true}', 'mask-data'))
        return scope, art

    def test_copy_preserves_print_order_quantities_finishes_and_metadata(self):
        source = print_packages.get_package(self.source)
        copied_id = self.copy()
        copied = print_packages.get_package(copied_id)
        self.assertEqual(self.rows(copied_id), self.rows(self.source))
        self.assertEqual(copied['total_cards'], 3)
        self.assertEqual([c['quantity'] for c in copied['card_groups']], [2, 1])
        self.assertIsNone(copied['alternate_image_scope_id'])
        self.assertTrue(set(c['print_package_card_id'] for c in source['cards']).isdisjoint(
            c['print_package_card_id'] for c in copied['cards']))
        print_packages.edit_card(copied_id, copied['cards'][0]['print_package_card_id'], 'quantity', {'quantity': 5})
        self.assertEqual(print_packages.get_package(copied_id)['total_cards'], 6)
        self.assertEqual(print_packages.get_package(self.source), source)

    def test_isolated_copy_keeps_artwork_and_masks_after_source_deleted(self):
        scope, art = self.isolate()
        copied_id = self.copy()
        copied_scope = print_packages.get_package(copied_id)['alternate_image_scope_id']
        self.assertNotEqual(copied_scope, scope)
        with closing(database.get_db_connection()) as conn, conn:
            mask = conn.execute('SELECT settings,mask_png_base64 FROM card_spot_foil WHERE scope_token=?',
                                (copied_scope,)).fetchone()
            self.assertEqual(tuple(mask), ('{"foil":true}', 'mask-data'))
            conn.execute('UPDATE alternate_image_isolation SET is_enabled=0 WHERE image_scope_id=?', (copied_scope,))
            self.assertEqual(conn.execute('SELECT is_enabled FROM alternate_image_isolation WHERE image_scope_id=?',
                                          (scope,)).fetchone()[0], 1)
        print_packages.delete_package(self.source)
        self.assertTrue(art.exists())
        self.assertEqual(print_packages.get_package(copied_id)['total_cards'], 3)
        with closing(database.get_db_connection()) as conn:
            self.assertIsNotNone(conn.execute('SELECT 1 FROM card_spot_foil WHERE scope_token=?', (copied_scope,)).fetchone())
        print_packages.delete_package(copied_id)
        self.assertFalse(art.exists())

    def test_delete_copy_preserves_original(self):
        self.isolate()
        original = print_packages.get_package(self.source)
        copied_id = self.copy()
        response = self.client.post(f'/print-packages/{copied_id}/delete')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json['view_url'], '/print-packages')
        self.assertEqual(print_packages.get_package(self.source), original)
        with closing(database.get_db_connection()) as conn:
            for table in ('print_packages', 'print_package_cards', 'print_package_history'):
                self.assertEqual(conn.execute(f'SELECT COUNT(*) FROM {table} WHERE package_id=?', (copied_id,)).fetchone()[0], 0)

    def test_empty_run_and_long_repeated_copy_names(self):
        self.source = print_packages.create_package('x' * 160)
        first, second = (print_packages.get_package(self.copy()) for _ in range(2))
        self.assertEqual(first['total_cards'], 0)
        self.assertEqual(second['total_cards'], 0)
        self.assertEqual(len(first['name']), 160)
        self.assertEqual(len(second['name']), 160)
        self.assertTrue(first['name'].endswith(' (copy)'))
        self.assertTrue(second['name'].endswith(' (copy 2)'))

    def test_failed_copy_rolls_back_cards_scope_and_masks(self):
        self.isolate()
        with closing(database.get_db_connection()) as conn:
            tables = ('print_packages', 'print_package_cards', 'print_package_history',
                      'alternate_image_scopes', 'alternate_image_isolation', 'card_spot_foil')
            before = {t: [tuple(r) for r in conn.execute('SELECT * FROM ' + t)] for t in tables}
        with patch.object(print_packages, '_record', side_effect=sqlite3.OperationalError('test failure')):
            with self.assertRaises(sqlite3.OperationalError):
                print_packages.copy_package(self.source)
        with closing(database.get_db_connection()) as conn:
            self.assertEqual(before, {t: [tuple(r) for r in conn.execute('SELECT * FROM ' + t)] for t in tables})

    def test_missing_run_returns_404_and_copy_requires_post(self):
        self.assertEqual(self.client.get(f'/print-packages/{self.source}/copy').status_code, 405)
        for action in ('copy', 'delete'):
            response = self.client.post('/print-packages/99999/' + action)
            self.assertEqual(response.status_code, 404)
            self.assertFalse(response.json['ok'])
        self.assertEqual(len(print_packages.list_packages()), 1)


if __name__ == '__main__':
    unittest.main()
