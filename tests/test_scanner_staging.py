"""Recoverable batch tests using a temporary scanner-only database."""
from pathlib import Path
from tempfile import TemporaryDirectory
import sqlite3
import subprocess
import sys
from threading import Event as Signal, Thread
import time
import unittest
from unittest.mock import Mock, patch

import numpy as np

from scanner.camera import View
from scanner.staging import Batch, Intake
from scanner.tracking import Event, TrackingPolicy


def captured(uid):
    return Event("captured", uid, np.full((936, 672, 3), 120, dtype=np.uint8))


class StagingTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "test.scan.sqlite3"
        self.batch = Batch(self.path)
        self.reader = Mock()
        self.reader.identify.return_value = {"status": "matched", "candidates": []}

    def test_protect_non_scanner_files(self):
        with self.assertRaises(ValueError):
            Batch(self.path.parent / "cards.db")
        other = self.path.parent / "other.scan.sqlite3"
        db = sqlite3.connect(other)
        db.execute("CREATE TABLE non_scanner(data TEXT)")
        db.close()
        with self.assertRaises(ValueError):
            Batch(other)

    def test_resume_pending_and_ignore_old_acknowledgement(self):
        a, b = captured("a"), captured("b")
        self.assertTrue(self.batch.stage(a))
        self.assertTrue(self.batch.stage(b))
        reopened = Batch(self.path)
        self.assertEqual(reopened.locked_id, "b")
        self.assertFalse(reopened.stage(a))
        reopened.release(a.capture_id)
        self.assertEqual(reopened.locked_id, "b")
        self.assertTrue(reopened.process_next(self.reader))
        self.assertEqual([r["status"] for r in reopened.results()], ["identified", "pending"])
        self.assertEqual(reopened.results(after=1)[0]["capture_id"], "b")
        self.assertTrue(reopened.process_next(self.reader))
        self.assertFalse(reopened.process_next(self.reader))

    def test_ocr_failure_is_retryable_and_does_not_block(self):
        self.batch.stage(captured("a"))
        self.batch.stage(captured("b"))
        self.reader.identify.side_effect = [RuntimeError("boom"), {"status": "unresolved"}, {"status": "matched"}]
        self.batch.process_next(self.reader)
        self.batch.process_next(self.reader)
        self.assertEqual([r["status"] for r in self.batch.results()], ["failed", "review"])
        self.assertTrue(self.batch.retry("a"))
        self.batch.process_next(self.reader)
        self.assertEqual([r["status"] for r in self.batch.results()], ["identified", "review"])

    def test_indexed_counts_filtered_pages_and_one_retry_per_failure(self):
        for uid in ("a", "b", "c", "d", "e"):
            self.batch.stage(captured(uid))
        self.reader.identify.side_effect = [OSError(), {"status": "matched"}, ValueError(),
                                            {"status": "provisional"}, RuntimeError()]
        with self.batch.worker(self.reader) as step:
            while step():
                pass
        self.assertTrue(self.batch.undo("e"))
        self.assertEqual(self.batch.results(status="undone"), [])
        with patch("scanner.staging.json.loads", side_effect=AssertionError("read a payload")):
            self.assertEqual(self.batch.counts(), {"failed": 2, "identified": 1, "provisional": 1})
        page = self.batch.results(status="failed", limit=1)
        self.assertEqual([r["capture_id"] for r in page], ["a"])
        second = self.batch.results(status="failed", after=page[0]["sequence"])
        self.assertEqual([r["capture_id"] for r in second], ["c"])
        self.assertEqual(self.batch.retry_failed(), 2)
        self.assertEqual(self.batch.retry_failed(), 0)
        self.reader.identify.side_effect = [OSError(), {"status": "matched"}]
        with Batch(self.path).worker(self.reader) as step:
            self.assertTrue(step())
            self.assertTrue(step())
            self.assertFalse(step())
        self.assertEqual(self.batch.counts(), {"failed": 1, "identified": 2, "provisional": 1})
        self.assertEqual(self.batch.locked_id, "e")

    def test_resume_with_no_pending_work_skips_library_and_model(self):
        import io
        import json
        from scanner import replay

        self.batch.stage(captured("failed"))
        self.reader.identify.side_effect = OSError("unavailable")
        self.batch.process_next(self.reader)
        with patch.object(sys, "argv", ["replay", "--batch", str(self.path)]), \
                patch.object(replay.PrintingIndex, "open", side_effect=AssertionError("opened library")), \
                patch.object(replay, "warm_reader", side_effect=AssertionError("warmed OCR")), \
                patch("sys.stdout", new_callable=io.StringIO) as console:
            replay.main()
        summary = json.loads(console.getvalue())
        self.assertEqual(summary["captures"], {"failed": 1})
        self.assertIsNone(summary["provider"])

    def test_replay_explicit_recovery_does_not_loop_on_an_unreadable_item(self):
        import io
        import json
        from scanner import replay

        self.batch.stage(captured("broken"))
        self.reader.identify.side_effect = ValueError()
        self.batch.process_next(self.reader)
        self.batch.stage(captured("new"))
        resumed = Mock()
        resumed.lines.provider = "offline-test"
        resumed.identify.side_effect = [ValueError(), {"status": "matched"}]
        args = ["replay", "--batch", str(self.path), "--retry-failed", "--skip-credits"]
        with patch.object(sys, "argv", args), patch("sys.stdout", new_callable=io.StringIO) as console, \
                patch.object(replay.PrintingIndex, "open"), patch.object(replay.SymbolIndex, "open"), \
                patch.object(replay, "warm_reader"), patch.object(replay, "CameraReader", return_value=resumed) as ctor:
            replay.main()
        self.assertFalse(ctor.call_args.kwargs["review_credits"])
        self.assertEqual(resumed.identify.call_count, 2)
        self.assertEqual(json.loads(console.getvalue())["captures"], {"failed": 1, "identified": 1})
        self.assertEqual(self.batch.locked_id, "new")

    def test_undo_wins_over_late_ocr_and_upload(self):
        event = captured("gone")
        self.batch.stage(event)

        def undo_while_running(crop):
            self.batch.undo(event.capture_id)
            return {"status": "matched"}

        self.reader.identify.side_effect = undo_while_running
        self.batch.process_next(self.reader)
        self.assertEqual(self.batch.results(), [])
        self.assertEqual(self.batch.locked_id, event.capture_id)
        self.assertFalse(self.batch.stage(event))
        self.assertFalse(self.batch.retry(event.capture_id))
        self.assertEqual(self.batch.results(), [])

    def test_disk_failure_pauses_until_same_id_is_saved(self):
        intake = Intake(self.batch, Mock())
        event = captured("retry")
        intake.tracker.feed = Mock(return_value=event)
        with patch.object(self.batch, "stage", side_effect=sqlite3.OperationalError("full")):
            self.assertEqual(intake.feed(None, 1).state, "save_failed")
            self.assertEqual(intake.feed(None, 2).state, "save_failed")
            intake.tracker.feed.assert_called_once()
        self.assertEqual(self.batch.results(), [])
        self.assertEqual(intake.retry_save().state, "queued")
        self.assertEqual(intake.retry_save().state, "idle")
        self.assertEqual(self.batch.results()[0]["capture_id"], "retry")

    def test_alternate_read_only_updates_the_original_capture(self):
        event = captured("one")
        event.alternate = np.full_like(event.crop, 205)
        self.batch.stage(event)
        self.reader.identify_pair.return_value = {"status": "matched", "recovered_from": "weak_ocr"}
        Batch(self.path).process_next(self.reader)
        self.reader.identify_pair.assert_called_once()
        self.assertEqual(len(self.batch.results()), 1)
        self.assertEqual(self.batch.results()[0]["capture_id"], "one")
        with self.batch._connect() as db:
            self.assertIsNone(db.execute("SELECT alternate FROM captures").fetchone()[0])

    def test_queue_benchmark_exercises_overlap_and_resubmissions(self):
        from scanner.staging_benchmark import run_queue
        frame = captured("subject").crop
        self.reader.identify_pair.return_value = {"status": "matched", "candidates": [{"card_uuid": "u"}]}
        result = run_queue(self.path.with_name("probe.scan.sqlite3"), self.reader, [("u", frame, frame)], 24)
        self.assertEqual(result["outcomes"], {"correct": 24})
        self.assertEqual(result["duplicate_submissions"], 2)
        self.assertEqual(self.reader.identify_pair.call_count, 24)

    def test_live_writer_commits_each_capture_before_returning(self):
        with self.batch.writer() as writer:
            self.assertEqual(writer.db.execute("PRAGMA synchronous").fetchone()[0], 2)
            self.assertTrue(writer.stage(captured("one")))
            self.assertFalse(writer.db.in_transaction)
            self.assertEqual(self.batch.locked_id, "one")
            self.assertEqual(self.batch.results()[0]["status"], "pending")
            self.assertTrue(self.batch.process_next(self.reader))
            writer.release("one")
            self.assertIsNone(self.batch.locked_id)
            self.assertTrue(writer.stage(captured("two")))
            self.assertFalse(writer.stage(captured("one")))
            self.assertEqual(self.batch.locked_id, "two")
            self.assertEqual([r["status"] for r in self.batch.results()], ["identified", "pending"])

    def test_background_completion_waits_for_busy_writer_without_rereading(self):
        self.batch.stage(captured("busy"))
        ready = Signal()

        def busy_writer():
            with self.batch._connect() as db, db:
                db.execute("BEGIN IMMEDIATE")
                ready.set()
                time.sleep(.45)

        thread = Thread(target=busy_writer)
        thread.start()
        try:
            self.assertTrue(ready.wait(5))
            with self.batch.worker(self.reader) as step:
                self.assertTrue(step())
                self.assertFalse(step())
        finally:
            thread.join(5)
        self.reader.identify.assert_called_once()
        self.assertEqual(self.batch.results()[0]["status"], "identified")

    def test_exit_mid_recognition_keeps_wal_lock_and_both_views(self):
        # The child owns only this test's disposable batch. Pin a WAL reader so
        # SQLite cannot simply checkpoint the last connection before the exit.
        child = """
import os, sqlite3, sys
import numpy as np
from scanner.staging import Batch
from scanner.tracking import Event
batch = Batch(sys.argv[1])
pin = sqlite3.connect(sys.argv[1])
pin.execute('BEGIN')
pin.execute('SELECT * FROM batch').fetchall()
image = np.full((936, 672, 3), 120, np.uint8)
class Interrupted:
    def identify_pair(self, primary, alternate):
        os._exit(37)
with batch.capture_owner(), batch.writer() as writer:
    writer.stage(Event('captured', 'held', image, image + 15))
    batch.process_next(Interrupted())
"""
        process = subprocess.run([sys.executable, "-B", "-c", child, str(self.path)],
                                 cwd=Path(__file__).resolve().parents[1], timeout=30, capture_output=True)
        self.assertEqual(process.returncode, 37, process.stderr)
        reopened = Batch(self.path)
        with reopened.capture_owner() as held:
            self.assertEqual(held, "held")
        self.assertEqual(reopened.results()[0]["status"], "pending")
        self.assertFalse(reopened.stage(captured("held")))
        self.reader.identify_pair.return_value = {"status": "matched"}
        self.assertTrue(reopened.process_next(self.reader))
        self.reader.identify_pair.assert_called_once()
        self.assertFalse(reopened.process_next(self.reader))
        self.assertEqual([r["status"] for r in reopened.results()], ["identified"])
        self.assertEqual(reopened.locked_id, "held")

    def test_damaged_view_recovers_without_losing_the_good_crop(self):
        for uid in ("bad-primary", "bad-alternate", "neither"):
            event = captured(uid)
            event.alternate = np.full_like(event.crop, 205)
            self.batch.stage(event)
        with self.batch._connect() as db, db:
            db.execute("UPDATE captures SET crop=X'01' WHERE capture_id!='bad-alternate'")
            db.execute("UPDATE captures SET alternate=X'02' WHERE capture_id!='bad-primary'")
            backup = db.execute("SELECT alternate FROM captures WHERE capture_id='bad-primary'").fetchone()[0]
        for _ in range(3):
            self.assertTrue(self.batch.process_next(self.reader))
        rows = self.batch.results()
        self.assertEqual([r["status"] for r in rows], ["identified", "identified", "failed"])
        self.assertEqual(rows[0]["result"]["recovered_from"], "damaged_primary")
        self.assertEqual(self.reader.identify.call_count, 2)
        self.reader.identify_pair.assert_not_called()
        with self.batch._connect() as db:
            saved = db.execute("SELECT crop,alternate FROM captures WHERE capture_id='bad-primary'").fetchone()
            self.assertEqual(saved, (backup, None))

    def test_resume_requires_verified_clear(self):
        self.batch.stage(captured("a"))
        detector = Mock()
        detector.detect.return_value = View("card")
        intake = Intake(self.batch, detector, TrackingPolicy(allow_slides=False))
        for tick in range(4):
            self.assertEqual(intake.feed(None, tick * 50).state, "held")
        detector.detect.return_value = View("clear")
        for tick in range(4, 7):
            intake.feed(None, tick * 50)
        self.assertIsNone(Batch(self.path).locked_id)


if __name__ == "__main__":
    unittest.main()
