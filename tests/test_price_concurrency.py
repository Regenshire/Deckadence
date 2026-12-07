"""Real SQLite contention, cache recovery, and short maintenance transactions."""
import sqlite3
import tempfile
import threading
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from db import database
from db.market_prices import PriceEngine
from db.sealed_prices import SealedPriceEngine


CARD = "11111111-1111-4111-8111-111111111111"
SCRYFALL = "22222222-2222-4222-8222-222222222222"


class PriceConcurrencyTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.path = Path(temporary.name) / "cards.db"
        with closing(self.connect()) as conn, conn:
            conn.executescript("""
                CREATE TABLE chaos_cards(card_uuid TEXT PRIMARY KEY, scryfall_id TEXT);
                CREATE TABLE simulator_sealed_products(product_uuid TEXT PRIMARY KEY,
                    set_code TEXT, booster_name TEXT, category TEXT, name TEXT, tcg_id TEXT, ck_id TEXT);
            """)
            conn.execute("INSERT INTO chaos_cards VALUES (?,?)", (CARD, SCRYFALL))
            conn.execute("INSERT INTO simulator_sealed_products VALUES ('box','TST','draft','booster_pack','Test','123','456')")
        self.cards = PriceEngine(connect=self.connect, clock=lambda: 1000)
        self.sealed = SealedPriceEngine(connect=self.connect, clock=lambda: 1000)
        self.cards.initialize()
        self.sealed.initialize()
        self.cards._save("manapool", [CARD], [(CARD, "normal", 1234, 2, None, None)], 1000)
        self.sealed._save("manapool", ["box"], [("box", 5678, 2, None)], None)

    def connect(self, factory=sqlite3.Connection):
        conn = sqlite3.connect(self.path, timeout=.15, factory=factory)
        conn.row_factory = sqlite3.Row
        return conn

    def test_two_readers_can_read_and_lookups_do_not_write(self):
        statements = []

        def traced():
            conn = self.connect()
            conn.set_trace_callback(statements.append)
            return conn

        self.cards.connect = traced
        self.sealed.connect = traced
        with closing(self.connect()) as reader:
            self.assertEqual(reader.execute("PRAGMA journal_mode").fetchone()[0], "delete")
            reader.execute("BEGIN")
            reader.execute("SELECT * FROM chaos_cards").fetchall()
            self.assertEqual(self.cards.lookup([CARD], refresh=False)[0]["prices"]["manapool"]["price"], 12.34)
            self.assertEqual(self.sealed.lookup("TST", "draft", refresh=False)["prices"]["manapool"]["price"], 56.78)
        self.assertTrue(statements)
        self.assertTrue(all(sql.lstrip().upper().startswith("SELECT") for sql in statements), statements)

    def test_exclusive_writer_returns_retryable_state_then_recovers(self):
        with closing(self.connect()) as writer:
            writer.execute("BEGIN EXCLUSIVE")
            with self.assertNoLogs("db.market_prices", level="WARNING"), self.assertNoLogs("db.sealed_prices", level="WARNING"):
                cards = self.cards.lookup([CARD], refresh=False)
                sealed = self.sealed.lookup("TST", "draft", refresh=False)
            for prices in (cards[0]["prices"], sealed["prices"]):
                for quote in prices.values():
                    self.assertEqual(quote["status"], "loading")
                    self.assertEqual(quote["error"], "cache_busy")
            writer.rollback()
        self.assertEqual(self.cards.lookup([CARD], refresh=False)[0]["prices"]["manapool"]["price"], 12.34)
        self.assertEqual(self.sealed.lookup("TST", "draft", refresh=False)["prices"]["manapool"]["price"], 56.78)

    def test_background_saves_wait_past_page_timeout(self):
        for engine, save in (
            (self.cards, lambda: self.cards._save("manapool", [CARD], [(CARD, "normal", 1500, 3, None, None)], 1000)),
            (self.sealed, lambda: self.sealed._save("manapool", ["box"], [("box", 6000, 3, None)], None)),
        ):
            with self.subTest(engine=type(engine).__name__), closing(self.connect()) as writer:
                writer.execute("BEGIN IMMEDIATE")
                started, finished = threading.Event(), threading.Event()
                errors = []

                def connected():
                    conn = self.connect()
                    started.set()
                    return conn

                def work():
                    try:
                        save()
                    except Exception as exc:
                        errors.append(exc)
                    finally:
                        finished.set()

                engine.connect = connected
                worker = threading.Thread(target=work)
                worker.start()
                try:
                    self.assertTrue(started.wait(2))
                    self.assertFalse(finished.wait(.3), "Worker gave up at the page timeout")
                finally:
                    writer.rollback()
                    worker.join(6)
                self.assertFalse(worker.is_alive())
                self.assertEqual(errors, [])
        self.assertEqual(self.cards.lookup([CARD], refresh=False)[0]["prices"]["manapool"]["price"], 15)
        self.assertEqual(self.sealed.lookup("TST", "draft", refresh=False)["prices"]["manapool"]["price"], 60)

    def test_catalogue_releases_lock_between_batches_and_marks_complete_last(self):
        for engine, quotes_table, checks_table, save in (
            (self.cards, "market_price_quotes", "market_price_checks",
             lambda: self.cards._save("cardkingdom", ["*"], [(str(n), "normal", 100, 1, None, None) for n in range(1001)], 1000)),
            (self.sealed, "sealed_price_quotes", "sealed_price_checks",
             lambda: self.sealed._save("cardkingdom", ["*"], [(str(n), 100, 1, None) for n in range(1001)], None)),
        ):
            with self.subTest(engine=type(engine).__name__):
                observations = []
                connect = self.connect

                class ObservedConnection(sqlite3.Connection):
                    def __exit__(connection, *args):
                        result = super().__exit__(*args)
                        with closing(connect()) as other:
                            # A second writer proves the first has released its lock.
                            other.execute("BEGIN IMMEDIATE")
                            observations.append((
                                other.execute(f"SELECT count(*) FROM {quotes_table} WHERE provider='cardkingdom'").fetchone()[0],
                                other.execute(f"SELECT count(*) FROM {checks_table} WHERE provider='cardkingdom'").fetchone()[0],
                            ))
                            other.rollback()
                        return result

                engine.connect = lambda: connect(factory=ObservedConnection)
                save()
                self.assertEqual(observations, [(400, 0), (800, 0), (1001, 0), (1001, 1)])

    def test_interrupted_catalogue_does_not_mark_partial_feed_complete(self):
        with closing(self.connect()) as conn:
            conn.execute("""CREATE TRIGGER fail_price BEFORE INSERT ON market_price_quotes
                WHEN NEW.printing_id='400' BEGIN SELECT RAISE(ABORT, 'interrupted'); END""")
        quotes = [(str(n), "normal", 100, 1, None, None) for n in range(801)]
        with self.assertRaises(sqlite3.IntegrityError):
            self.cards._save("cardkingdom", ["*"], quotes, 1000)
        with closing(self.connect()) as conn:
            self.assertEqual(conn.execute("SELECT count(*) FROM market_price_quotes WHERE provider='cardkingdom'").fetchone()[0], 400)
            self.assertEqual(conn.execute("SELECT count(*) FROM market_price_checks WHERE provider='cardkingdom'").fetchone()[0], 0)
            conn.execute("DROP TRIGGER fail_price")
        self.cards._save("cardkingdom", ["*"], quotes, 1000)
        with closing(self.connect()) as conn:
            self.assertEqual(conn.execute("SELECT count(*) FROM market_price_quotes WHERE provider='cardkingdom'").fetchone()[0], 801)

    def test_real_database_errors_are_not_reported_as_busy(self):
        with closing(self.connect()) as conn:
            conn.execute("DROP TABLE market_price_quotes")
        with self.assertLogs("db.market_prices", level="WARNING"):
            quote = self.cards.lookup([CARD], refresh=False)[0]["prices"]["manapool"]
        self.assertEqual(quote["status"], "error")
        self.assertEqual(quote["error"], "cache_unavailable")


class CleanupConcurrencyTests(unittest.TestCase):
    def test_file_cleanup_does_not_hold_database_write_lock_and_retries_failures(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            path = root / "cards.db"
            art = root / "art"
            (art / "isolation").mkdir(parents=True)
            for name in ("one", "two", "retry"):
                (art / "isolation" / name).write_text(name)
            with closing(sqlite3.connect(path)) as conn, conn:
                conn.executescript("""
                    CREATE TABLE alternate_image_scopes(image_scope_id TEXT);
                    CREATE TABLE alternate_image_isolation(image_scope_id TEXT, local_image_path TEXT, fullbleed_image_path TEXT);
                    CREATE TABLE alternate_sources(local_image_path TEXT, fullbleed_image_path TEXT);
                    CREATE TABLE _isolation_gc_queue(path TEXT PRIMARY KEY, attempts INTEGER DEFAULT 0, last_error TEXT);
                    CREATE TABLE concurrent_work(value TEXT);
                """)
                conn.executemany("INSERT INTO _isolation_gc_queue(path) VALUES (?)", [("art/isolation/" + n,) for n in ("one", "two", "retry")])
            original_remove = database.os.remove

            def checked_remove(filename):
                with closing(sqlite3.connect(path, timeout=.15)) as other, other:
                    other.execute("INSERT INTO concurrent_work VALUES (?)", (str(filename),))
                if Path(filename).name == "retry":
                    raise PermissionError("File temporarily in use")
                original_remove(filename)

            with patch.multiple(database, DATABASE_PATH=str(path), RUNTIME_BASE_DIR=str(root), ALTERNATE_SOURCE_DIR=str(art)):
                with patch.object(database.os, "remove", side_effect=checked_remove), self.assertLogs("db.database", level="WARNING"):
                    result = database.IsolationStorage.collect()
                self.assertNotIn("error", result)
                self.assertEqual(result["files_deleted"], 2)
                self.assertEqual(result["pending_files"], 1)
                with closing(sqlite3.connect(path)) as conn:
                    self.assertEqual(conn.execute("SELECT count(*) FROM concurrent_work").fetchone()[0], 3)
                    self.assertEqual(conn.execute("SELECT attempts FROM _isolation_gc_queue").fetchone()[0], 1)
                self.assertEqual(database.IsolationStorage.collect()["pending_files"], 0)


if __name__ == "__main__":
    unittest.main()
