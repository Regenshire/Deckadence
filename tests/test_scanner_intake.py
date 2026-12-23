"""Offline intake tests with real disposable SQLite batches and deterministic writer stalls."""
from pathlib import Path
import sqlite3
import time
from tempfile import TemporaryDirectory
from threading import Event as Signal
import unittest
from unittest.mock import Mock, patch

import numpy as np

from scanner.camera import HEIGHT, WIDTH, View
from scanner.intake import BufferedIntake, UnsavedCaptures
from scanner.staging import Batch, _CaptureWriter
from scanner.tracking import TrackingPolicy


class IntakeTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.batch = Batch(Path(temp.name) / "buffer.scan.sqlite3")
        self.detector = Mock()
        self.detector.detect.side_effect = lambda view: view
        self.policy = TrackingPolicy(allow_slides=False)
        corners = np.float32([[0, 0], [WIDTH, 0], [WIDTH, HEIGHT], [0, HEIGHT]])
        self.card = View("card", corners, np.full((HEIGHT, WIDTH, 3), 155, np.uint8),
                         1., np.ones((1, 1, 1), np.float32))
        self.empty = View("clear")

    def intake(self, capacity=8):
        return BufferedIntake(self.batch, self.detector, self.policy, capacity=capacity)

    def present(self, intake, view, start=0):
        for stamp in (start, start + 50, start + 100):
            event = intake.feed(view, stamp)
        return event

    def test_slow_commit_preserves_gap_and_second_identical_copy(self):
        started, finish = Signal(), Signal()
        original = _CaptureWriter.stage

        def stalled(writer, event):
            started.set()
            if not finish.wait(5):
                raise TimeoutError()
            return original(writer, event)

        with patch.object(_CaptureWriter, "stage", stalled), self.intake(capacity=3) as intake:
            try:
                first = self.present(intake, self.card)
                self.assertTrue(started.wait(5))
                self.assertEqual(first.state, "saving")
                self.assertIsNone(intake.poll())
                self.assertEqual(self.batch.results(), [])
                self.assertEqual(self.present(intake, self.empty, 150).state, "releasing")
                second = self.present(intake, self.card, 300)
                self.assertEqual(second.state, "saving")
                self.assertNotEqual(first.capture_id, second.capture_id)
                self.assertIsNone(intake.poll())
                self.assertIsNone(self.batch.locked_id)
                self.assertEqual(intake.feed(self.card, 450).state, "backpressure")
                self.assertEqual(self.detector.detect.call_count, 9)
            finally:
                finish.set()
            receipts = [intake.poll(wait=True) for _ in range(3)]
            self.assertEqual([r.state for r in receipts], ["queued", "released", "queued"])
            self.assertEqual([r.capture_id for r in receipts], [first.capture_id, first.capture_id, second.capture_id])
            self.assertEqual(intake.feed(self.card, 450).state, "held")
        self.assertEqual(self.batch.locked_id, second.capture_id)
        self.assertEqual([r["capture_id"] for r in self.batch.results()], [first.capture_id, second.capture_id])

    def test_resume_while_writing_preserves_hold_and_discards_late_frames(self):
        with self.intake(capacity=3) as intake:
            with self.batch._connect() as db, db:
                db.execute("BEGIN IMMEDIATE")
                old = intake.generation
                first = self.present(intake, self.card, 2000)
                self.assertEqual(first.state, "saving")
                self.assertEqual(intake.feed(self.empty, 2150).state, "clearing")
                self.assertEqual(intake.feed(self.empty, 2200).state, "clearing")
                current = intake.resume()
                self.assertNotEqual(current, old)
                calls = self.detector.detect.call_count
                for stamp in (2250, 2300, 2350):
                    self.assertEqual(intake.feed(self.empty, stamp, generation=old).state, "stale")
                self.assertEqual(self.detector.detect.call_count, calls)
                self.assertEqual(intake.feed(self.empty, 0, generation=current).state, "clearing")
                self.assertEqual(self.present(intake, self.card, 50).state, "held")
                self.assertEqual(self.present(intake, self.empty, 200).state, "releasing")
                # The release is still in memory. Restoring a persisted lock
                # here could lose the next identical copy.
                new = intake.resume()
                second = self.present(intake, self.card)
                self.assertEqual(second.state, "saving")
                self.assertNotEqual(second.capture_id, first.capture_id)
                self.assertEqual(intake.feed(self.empty, 150, generation=current).state, "stale")
                self.assertEqual(intake.feed(self.card, 150, generation=new).state, "backpressure")
                self.assertIsNone(intake.poll())
            receipts = [intake.poll(wait=True) for _ in range(3)]
            self.assertEqual([(r.state, r.capture_id) for r in receipts],
                             [("queued", first.capture_id), ("released", first.capture_id),
                              ("queued", second.capture_id)])
            self.assertEqual(intake.feed(self.card, 150, generation=new).state, "held")
        self.assertEqual(intake.feed(self.card, 200, generation=new).state, "stale")
        self.assertEqual(self.batch.counts(), {"pending": 2})
        self.assertEqual(self.batch.locked_id, second.capture_id)
        with self.assertRaises(RuntimeError):
            intake.resume()

    def test_resume_does_not_join_partial_stability_across_timelines(self):
        with self.intake() as intake:
            for stamp in (0, 50):
                self.assertEqual(intake.feed(self.card, stamp).state, "stabilizing")
            token = intake.resume()
            for stamp in (100, 150):
                self.assertEqual(intake.feed(self.card, stamp, generation=token).state, "stabilizing")
            self.assertEqual(intake.feed(self.card, 200, generation=token).state, "saving")
            intake.resume()
            self.assertEqual(intake.poll(wait=True).state, "queued")
            self.assertEqual(intake.feed(self.card, 0).state, "held")

    def test_cold_handoff_reads_committed_lock_after_undo(self):
        standby = BufferedIntake(Batch(self.batch.path), self.detector, self.policy)
        with self.intake() as intake:
            previous = intake.generation
            with self.batch._connect() as db, db:
                db.execute("BEGIN IMMEDIATE")
                first = self.present(intake, self.card)
                with self.assertRaises(BlockingIOError):
                    with standby:
                        self.fail("A second capture producer opened during the handoff")
            self.assertEqual(intake.poll(wait=True).state, "queued")
            self.assertTrue(self.batch.undo(first.capture_id))
        with standby:
            self.assertEqual(standby.feed(self.empty, 1000, generation=previous).state, "stale")
            held = self.present(standby, self.card)
            self.assertEqual((held.state, held.capture_id), ("held", first.capture_id))
            self.assertEqual(self.batch.results(), [])
            self.assertEqual(self.present(standby, self.empty, 150).state, "releasing")
            second = self.present(standby, self.card, 300)
            self.assertEqual(second.state, "saving")
        self.assertEqual([r["capture_id"] for r in self.batch.results()], [second.capture_id])

    def test_resume_during_failed_save_keeps_retry_and_undo(self):
        original = _CaptureWriter.stage

        def interrupted(writer, event):
            original(writer, event)
            raise OSError("acknowledgement lost")

        with self.intake() as intake:
            with patch.object(_CaptureWriter, "stage", interrupted):
                first = self.present(intake, self.card)
                self.assertEqual(intake.poll(wait=True).state, "save_failed")
            self.assertTrue(self.batch.undo(first.capture_id))
            token = intake.resume()
            self.assertEqual(intake.feed(self.card, 0, generation=token).state, "save_failed")
            self.assertTrue(intake.retry_save())
            receipt = intake.poll(wait=True)
            self.assertEqual((receipt.state, receipt.capture_id), ("undone", first.capture_id))
            self.assertEqual(self.present(intake, self.card).state, "held")
        self.assertEqual(self.batch.results(), [])
        self.assertEqual(self.batch.locked_id, first.capture_id)

    def test_brief_database_lock_does_not_interrupt_counting(self):
        # A separate transaction outlasts the synchronous writer's 250 ms wait.
        # The intake thread still receives a clear gap and the next identical card.
        with self.intake(capacity=3) as intake:
            with self.batch._connect() as db, db:
                db.execute("BEGIN IMMEDIATE")
                first = self.present(intake, self.card)
                self.present(intake, self.empty, 150)
                second = self.present(intake, self.card, 300)
                self.assertNotEqual(first.capture_id, second.capture_id)
                self.assertEqual(intake.feed(self.card, 450).state, "backpressure")
                time.sleep(.45)
                self.assertIsNone(intake.poll())
                self.assertEqual(self.batch.results(), [])
            receipts = [intake.poll(wait=True) for _ in range(3)]
            self.assertEqual([event.state for event in receipts], ["queued", "released", "queued"])
            self.assertEqual([event.capture_id for event in receipts],
                             [first.capture_id, first.capture_id, second.capture_id])
        self.assertEqual([row["capture_id"] for row in self.batch.results()],
                         [first.capture_id, second.capture_id])
        self.assertEqual(self.batch.locked_id, second.capture_id)

    def test_persistent_lock_still_pauses_and_recovers_the_same_capture(self):
        with self.intake() as intake:
            with self.batch._connect() as db, db:
                db.execute("BEGIN IMMEDIATE")
                first = self.present(intake, self.card)
                failed = intake.poll(wait=True)
                self.assertEqual((failed.state, failed.capture_id), ("save_failed", first.capture_id))
                self.assertEqual(intake.feed(self.empty, 150).state, "save_failed")
            self.assertTrue(intake.retry_save())
            receipt = intake.poll(wait=True)
            self.assertEqual((receipt.state, receipt.capture_id), ("queued", first.capture_id))
            self.assertEqual(intake.feed(self.empty, 150).state, "clearing")
        self.assertEqual([row["capture_id"] for row in self.batch.results()], [first.capture_id])

    def test_retry_after_uncertain_commit_cannot_double_count(self):
        original = _CaptureWriter.stage
        calls = []

        def uncertain(writer, event):
            calls.append(event.capture_id)
            saved = original(writer, event)
            if len(calls) == 1:
                raise OSError("interrupted after commit")
            return saved

        with patch.object(_CaptureWriter, "stage", uncertain), self.intake() as intake:
            event = self.present(intake, self.card)
            self.assertEqual(intake.poll(wait=True).state, "save_failed")
            self.assertEqual(intake.feed(self.empty, 150).state, "save_failed")
            self.assertEqual(self.detector.detect.call_count, 3)
            self.assertTrue(intake.retry_save())
            self.assertEqual(intake.poll(wait=True).state, "queued")
            self.assertFalse(intake.retry_save())
            self.assertEqual(intake.feed(self.empty, 150).state, "clearing")
            self.assertIsNone(intake.poll(wait=True))
        self.assertEqual(calls, [event.capture_id] * 2)
        self.assertEqual(len(self.batch.results()), 1)
        self.assertEqual(self.batch.locked_id, event.capture_id)

    def test_shutdown_failure_retains_ordered_uncommitted_tail(self):
        started, finish = Signal(), Signal()

        def unavailable(writer, uid):
            started.set()
            finish.wait(5)
            raise sqlite3.OperationalError("disk full")

        with self.assertRaises(UnsavedCaptures) as caught:
            with patch.object(_CaptureWriter, "release", unavailable), self.intake() as intake:
                first = self.present(intake, self.card)
                self.assertEqual(intake.poll(wait=True).state, "queued")
                try:
                    self.present(intake, self.empty, 150)
                    self.assertTrue(started.wait(5))
                    second = self.present(intake, self.card, 300)
                finally:
                    finish.set()
                self.assertEqual(intake.poll(wait=True).state, "save_failed")
        self.assertEqual(self.batch.locked_id, first.capture_id)
        self.assertEqual(len(self.batch.results()), 1)
        tail = caught.exception
        self.assertEqual(tail.pending_ids, (first.capture_id, second.capture_id))
        with self.intake():
            with self.assertRaises(BlockingIOError):
                tail.recover()
        self.assertEqual(tail.pending_ids, (first.capture_id, second.capture_id))
        self.assertEqual([r.state for r in tail.recover()], ["released", "queued"])
        self.assertEqual(tail.recover(), ())
        self.assertEqual(self.batch.locked_id, second.capture_id)
        self.assertEqual(len(self.batch.results()), 2)

    def test_close_drains_even_if_source_raises(self):
        with self.assertRaisesRegex(ValueError, "decoder"):
            with self.intake() as intake:
                saved = self.present(intake, self.card)
                raise ValueError("decoder unavailable")
        self.assertEqual(self.batch.locked_id, saved.capture_id)
        self.assertEqual(intake.poll().state, "queued")
        self.assertIsNone(intake.poll(wait=True))
        with self.assertRaises(RuntimeError):
            intake.feed(self.empty, 150)

    def test_bound_includes_unread_receipts_and_preserves_offered_frame(self):
        for invalid in (False, 0, 65, 1.5):
            with self.assertRaises(ValueError):
                self.intake(invalid)
        with self.intake(1) as intake:
            self.present(intake, self.card)
            self.assertEqual(intake.feed(self.empty, 150).state, "backpressure")
            self.assertEqual(intake.poll(wait=True).state, "queued")
            self.assertEqual(self.present(intake, self.empty, 150).state, "releasing")
        self.assertEqual(intake.poll().state, "released")
        self.assertIsNone(self.batch.locked_id)

    def test_replay_with_one_slot_delivers_every_frame_and_drains_ocr(self):
        from scanner.replay import replay
        frames = [self.card] * 4 + [self.empty] * 3
        reader = Mock()
        reader.identify.return_value = {"status": "matched"}
        with patch("scanner.replay.CardDetector", return_value=self.detector):
            result = replay(((i*50, view) for i, view in enumerate(frames * 12)), self.batch, reader,
                            mat=None, allow_slides=False, capacity=1)
        self.assertEqual(self.detector.detect.call_count, 84)
        self.assertEqual(result["queued"], 12)
        self.assertEqual(sum(result.values()), 84)
        self.assertEqual(reader.identify.call_count, 12)
        self.assertEqual([r["status"] for r in self.batch.results()], ["identified"] * 12)
        self.assertIsNone(self.batch.locked_id)


if __name__ == "__main__":
    unittest.main()
