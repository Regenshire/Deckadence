"""Headless camera tests. No scanner hardware, artwork downloads or live library."""
import unittest
from unittest.mock import Mock, patch

import cv2 as cv
import numpy as np

from scanner.camera import CardDetector, HEIGHT, WIDTH
from scanner.ocr import CameraReader
from scanner.tracking import CaptureTracker, TrackingPolicy


BOUNDS = np.float32([[380, 113], [891, 146], [860, 845], [356, 813]])


def mat(value=156):
    return np.full((960, 1280, 3), value, np.uint8)


def face(seed=0):
    """A high-detail printed target with a shared frame and different interiors."""
    card = np.full((HEIGHT, WIDTH, 3), 8, np.uint8)
    cv.rectangle(card, (27, 27), (645, 864), (165, 210, 233), -1)
    rng = np.random.default_rng(seed)
    pattern = rng.integers(0, 255, (36, 41, 3), dtype=np.uint8)
    card[100:520, 51:621] = cv.resize(pattern, (570, 420), interpolation=cv.INTER_CUBIC)
    for y in range(568, 835, 29):
        cv.putText(card, str(rng.integers(0, 1000000000, size=3)), (70, y),
                   cv.FONT_HERSHEY_SIMPLEX, .65, (20, 26, 31), 2)
    cv.putText(card, f"Sample card {seed}", (57, 85), cv.FONT_HERSHEY_SIMPLEX, 1.25, (12, 17, 24), 2)
    cv.putText(card, "R 0024", (44, 889), cv.FONT_HERSHEY_SIMPLEX, .45, (235, 235, 235))
    return card


def scene(card, corners=BOUNDS, background=None):
    src = np.float32([[0, 0], [WIDTH-1, 0], [WIDTH-1, HEIGHT-1], [0, HEIGHT-1]])
    transform = cv.getPerspectiveTransform(src, np.float32(corners))
    dst = mat() if background is None else background.copy()
    return cv.warpPerspective(card, transform, (dst.shape[1], dst.shape[0]),
                              dst=dst, borderMode=cv.BORDER_TRANSPARENT)


class CameraTests(unittest.TestCase):
    def setUp(self):
        self.detector = CardDetector()
        self.detector.calibrate(mat())
        self.source = face()
        self.card = scene(self.source)
        self.tracker = CaptureTracker(self.detector)
        self.t = 0

    def feed(self, *frames, step=50):
        events = []
        for frame in frames:
            self.t += step
            events.append(self.tracker.feed(frame, self.t))
        return events

    def hold(self, frame, count=4):
        return self.feed(*([frame] * count))

    def acquire(self):
        events = self.hold(self.card)
        self.assertEqual([x.state for x in events], ["stabilizing", "stabilizing", "captured", "held"])
        self.assertEqual(events[2].crop.shape, (HEIGHT, WIDTH, 3))
        return events[2].capture_id

    def test_perspective_and_orientation(self):
        for direction in (0, 1, 2, 3):
            with self.subTest(direction=direction):
                corners = np.roll(BOUNDS, direction, axis=0)
                if direction % 2:
                    corners = np.float32([[290, 247], [967, 216], [990, 719], [278, 705]])
                    corners = np.roll(corners, direction, axis=0)
                frame = scene(self.source, corners)
                view = self.detector.detect(frame)
                self.assertEqual(view.state, "card")
                errors = [cv.absdiff(view.crop, c).mean() for c in (self.source, self.source[::-1, ::-1])]
                self.assertLess(min(errors), 11)

    def test_low_contrast_mat_keeps_footer(self):
        background = mat(21)
        self.detector.calibrate(background)
        view = self.detector.detect(scene(self.source, background=background))
        self.assertEqual(view.state, "card")
        self.assertLess(np.max(np.abs(view.corners-BOUNDS)), 4)

    def test_clipped_frames_cannot_release_a_held_card_on_similar_mats(self):
        for shade, clipped in ((21, 0), (34, 2), (238, 255), (229, 254)):
            with self.subTest(shade=shade):
                empty = mat(shade)
                self.detector.calibrate(empty)
                self.tracker = CaptureTracker(self.detector)
                self.card = scene(self.source, background=empty)
                first = self.acquire()
                self.hold(mat(clipped), 5)
                self.assertEqual(self.tracker.locked_id, first)
                self.assertFalse(any(event.crop is not None for event in self.hold(self.card)))
                self.hold(empty)
                self.assertIsNone(self.tracker.locked_id)
                self.assertNotEqual(self.acquire(), first)

    def test_environment_replay_recovers_real_gaps_without_spurious_releases(self):
        from scanner.environment_benchmark import CASES, run
        result = run(len(CASES))
        for name in CASES:
            self.assertEqual(result["cases"][name], {"trials": 1}, name)

    def test_long_partial_card_clipped_at_either_side_keeps_lock(self):
        from scanner.tracking_benchmark import target, place
        empty = np.full((560, 680, 3), 130, np.uint8)
        self.detector.calibrate(empty)
        card = target(np.random.default_rng(42))
        whole = place(empty, card)
        first = self.hold(whole)[2].capture_id
        self.assertTrue(first)
        for x in (-328, -309, 650, 669):
            self.hold(place(empty, card, x=x))
            self.assertEqual(self.tracker.locked_id, first)
            self.assertFalse(any(e.crop is not None for e in self.hold(whole)))

    def test_drift_correction_does_not_learn_the_card_or_overwrite_calibration(self):
        from scanner.tracking_benchmark import target, place
        baseline = np.full((560, 680, 3), 19, np.uint8)
        self.detector.calibrate(baseline)
        card = target(np.random.default_rng(5))
        for shift in (10, -4, 9, 0):
            image = place(np.full_like(baseline, 19 + shift), card, angle=1.2)
            found = self.detector.detect(image)
            self.assertEqual(found.state, "card")
            self.assertLess(np.median(found.crop[881:913, 65:215]), 25)
            self.assertEqual(self.detector.detect(baseline).state, "clear")

    def test_video_grid_samples_every_tick_without_fractional_drift(self):
        from scanner.replay import video_frames

        class Source:
            def __init__(self, stamps):
                self.stamps = iter(stamps)

            def read(self):
                self.stamp = next(self.stamps, None)
                return self.stamp is not None, self.stamp

            def get(self, prop):
                return self.stamp

        for fps in (24, 30, 60):
            for origin in (0, 1000 / fps, 1745.315):
                frames = [origin + i * 1000 / fps for i in range(fps * 10)]
                sampled = list(video_frames(Source(frames), fps, fps))
                self.assertEqual([ts for ts, _ in sampled], frames)
            rate = min(fps, 30)
            self.assertEqual(len(list(video_frames(Source(frames), fps, rate))), rate * 10)
        self.assertEqual(len(list(video_frames(Source([0] * 60), 30, 30))), 60)
        self.assertEqual(len(list(video_frames(Source([10, 10, 5, 44]), 30, 30))), 2)

    def test_verified_gap_at_30_fps_counts_despite_fractional_rounding(self):
        self.acquire()
        for i in range(7, 11):
            self.tracker.feed(mat(), i * 1000 / 30)
        self.assertIsNone(self.tracker.locked_id)

    def test_invalid_frames_and_empty_areas_do_not_scan(self):
        for image in (None, mat(), np.zeros((32, 32), np.uint8), mat(10)):
            self.assertFalse(any(e.crop is not None for e in self.hold(image)))
        with self.assertRaises(ValueError):
            self.detector.calibrate(None)
        with self.assertRaises(ValueError):
            TrackingPolicy(stable_frames=1)

    def test_repeated_frame_timestamp_cannot_create_stability(self):
        self.assertEqual(self.tracker.feed(self.card, 42).state, "stabilizing")
        for timestamp in (42, 41, 42):
            self.assertEqual(self.tracker.feed(self.card, timestamp).state, "stale")
        self.assertEqual(self.tracker.feed(self.card, 55).state, "stabilizing")
        self.assertEqual(self.tracker.feed(self.card, 56).state, "stabilizing")
        self.assertEqual(self.tracker.feed(self.card, 151).state, "captured")

    def test_long_hold_rotation_glare_and_focus_loss(self):
        first = self.acquire()
        self.t += 30000
        glare = self.card.copy()
        cv.line(glare, (430, 900), (827, 0), (255, 255, 255), 140)
        frames = [self.card, glare, cv.GaussianBlur(self.card, (0, 0), 7),
                  scene(self.source[::-1, ::-1]), self.card]
        for frame in frames:
            events = self.hold(frame)
            self.assertFalse(any(e.crop is not None for e in events))
            self.assertEqual(self.tracker.locked_id, first)

    def test_identical_copy_requires_clear_interval(self):
        first = self.acquire()
        self.feed(mat(), mat())
        self.assertFalse(any(e.crop is not None for e in self.hold(self.card)))
        self.hold(mat(65))
        self.assertEqual(self.tracker.locked_id, first)
        self.hold(mat())
        self.assertIsNone(self.tracker.locked_id)
        self.assertNotEqual(self.acquire(), first)

    def test_identical_slide_does_not_increment(self):
        first = self.acquire()
        self.feed(*(scene(self.source, BOUNDS + [x, 0], self.card) for x in (421, 310, 240, 100)))
        self.hold(self.card)
        self.assertEqual(self.tracker.locked_id, first)

    def test_different_slide_increments_once(self):
        first = self.acquire()
        second = face(71)
        motion = [scene(second, BOUNDS + [x, 0], self.card) for x in (430, 325, 263, 140, 65)]
        events = self.feed(*motion) + self.hold(scene(second), 7)
        additions = [e.capture_id for e in events if e.crop is not None]
        self.assertEqual(len(additions), 1)
        self.assertNotEqual(additions[0], first)

    def test_unexplained_face_change_and_resume_hold_the_lock(self):
        first = self.acquire()
        self.hold(scene(face(2)))
        self.tracker.resume()
        self.t = 0
        self.hold(self.card)
        self.assertEqual(self.tracker.locked_id, first)
        restored = CaptureTracker(self.detector, locked_id=first)
        self.assertEqual(restored.feed(self.card, 0).state, "held")

    def test_pause_then_different_slide_after_reacquiring_previous_card(self):
        first = self.acquire()
        self.tracker.resume()
        self.t = 0
        self.hold(self.card)
        self.assertEqual(self.tracker.locked_id, first)
        second = face(71)
        self.feed(*(scene(second, BOUNDS + [x, 0], self.card) for x in (430, 325, 263, 140, 65)))
        self.assertEqual(sum(e.state == "captured" for e in self.hold(scene(second), 7)), 1)
        self.assertNotEqual(self.tracker.locked_id, first)

    def test_multiple_cards(self):
        a = scene(face(), BOUNDS - [310, 0])
        two = scene(face(3), BOUNDS + [310, 0], a)
        self.assertEqual(self.detector.detect(two).state, "multiple")
        self.assertFalse(any(e.crop is not None for e in self.hold(two)))

    def test_stale_clear_and_dropout_keep_lock(self):
        first = self.acquire()
        self.feed(mat())
        self.t += 1000
        self.feed(mat(), mat(), None)
        self.hold(self.card)
        self.assertEqual(self.tracker.locked_id, first)


class CameraReaderTests(unittest.TestCase):
    def make_reader(self, lines):
        index = Mock()
        index.lookup.side_effect = lambda reading, limit: dict(
            status="matched" if reading.name else "review",
            candidate_count=1,
            candidates=[dict(name="Stock Up", conflicts=[])],
        )
        return CameraReader(index, reader=Mock(side_effect=lines))

    def test_missing_spaces_and_rarity_prefix(self):
        reader = self.make_reader([[("StockUp", .98), ("U0024", .99), ("SOA·EN", .98)]])
        result = reader.identify(face())
        reading = reader.index.lookup.call_args.args[0]
        self.assertEqual((reading.name, reading.collector_number, reading.set_code),
                         ("Stock Up", "0024", "SOA"))
        self.assertIsNone(result["footer"]["premium_marker"])


    def test_joined_set_and_language_does_not_guess_finish(self):
        reader = self.make_reader([[("Stock Up", .96), ("U0024", .98), ("SOAEN", .99)]])
        data = reader.identify(face())
        self.assertEqual(data["footer"]["set_code"], "SOA")
        self.assertIsNone(data["footer"]["premium_marker"])
        self.assertTrue(reader.index.lookup.call_args.args[0].printed_footer)

    def test_title_retry_requires_exact_text_and_rechecks_variants(self):
        import sqlite3
        from scanner.retrieval import PrintingIndex
        db = sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        db.execute("""CREATE TABLE chaos_cards(card_uuid,card_name,set_code,collector_number,
                      face_name,front_face_name,back_face_name,scryfall_id,layout,type_line)""")
        db.execute("INSERT INTO chaos_cards VALUES('regular','Stock Up','SOA','24',NULL,NULL,NULL,NULL,NULL,NULL)")

        def scan(retry_title, confidence):
            lines = Mock(side_effect=[
                [("Stck Up", .93), ("U0024", .99), ("SOA·EN", .98)],
                [(retry_title, confidence), ("StckUp", .98)]])
            return CameraReader(PrintingIndex(db), reader=lines).identify(face())

        resolved = scan("StockUp", .94)
        self.assertEqual(resolved["status"], "matched")
        self.assertEqual(resolved["initial_title"]["text"], "Stck Up")
        self.assertEqual(resolved["ocr"]["title"]["text"], "StockUp")
        self.assertEqual(scan("StockUp", .68)["status"], "review")
        self.assertEqual(scan("Stack Up", .99)["status"], "review")
        db.execute("INSERT INTO chaos_cards VALUES('second','Stock Up','PSOA','24p',NULL,NULL,NULL,NULL,NULL,NULL)")
        with patch("scanner.ocr._stamp_year", return_value=""), patch("scanner.ocr._silver_stamp", return_value=False):
            self.assertEqual(scan("StockUp", .96)["reason"], "variant_evidence_required")

    def test_unknown_set_retry_requires_corroboration_and_literal_title(self):
        from scanner.retrieval import PrintingIndex
        import sqlite3
        db = sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        db.execute("""CREATE TABLE chaos_cards(card_uuid,card_name,set_code,collector_number,
                      face_name,front_face_name,back_face_name,scryfall_id,layout,type_line)""")
        db.execute("INSERT INTO chaos_cards VALUES('a','Forest','E01','101',NULL,NULL,NULL,NULL,NULL,NULL)")
        db.execute("INSERT INTO chaos_cards VALUES('b','Other','BLC','42',NULL,NULL,NULL,NULL,NULL,NULL)")
        index = PrintingIndex(db)

        def scan(code="EO1", other="E01 EN", score=.98, title="Forest"):
            lines = Mock(side_effect=[
                [(title, .95), ("101/106", .99), (code + " EN", .87)],
                [("E01", score), (other, .95), ("EO1 EN", .86)]])
            return CameraReader(index, reader=lines).identify(face())

        resolved = scan()
        self.assertEqual(resolved["status"], "matched")
        self.assertEqual(resolved["initial_set_line"]["text"], "EO1 EN")
        self.assertEqual(resolved["footer"]["set_code"], "E01")
        for rejected in (scan("BLC"), scan(other="BLC EN"), scan(other="E01 JP"),
                         scan(score=.8), scan(title="Other"), scan("ZZZ")):
            self.assertNotEqual(rejected["status"], "matched")
            self.assertNotIn("initial_set_line", rejected)

    def test_collector_retry_protects_real_numbers_and_requires_two_clean_reads(self):
        import sqlite3
        from scanner.retrieval import PrintingIndex
        db = sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        db.execute("""CREATE TABLE chaos_cards(card_uuid,card_name,set_code,collector_number,
                      face_name,front_face_name,back_face_name,scryfall_id,layout,type_line)""")
        db.execute("INSERT INTO chaos_cards VALUES('a','Stock Up','SOA','24',NULL,NULL,NULL,NULL,NULL,NULL)")

        def scan(raw, first, second, second_score=.96):
            lines = [[("StockUp", .94), (raw, .86), ("SOA·EN", .97)]]
            if "." in raw:
                lines.append([("", .05)] * 3)
            lines.append([(first, .93), (second, second_score)])
            return CameraReader(PrintingIndex(db), reader=Mock(side_effect=lines)).identify(face())

        for raw, full, narrow in (("24.", "24", "24"), ("RO024", "R0024", "0024"),
                                  ("R.0024", "R0024", "0024")):
            resolved = scan(raw, full, narrow)
            self.assertEqual(resolved["status"], "matched", raw)
            self.assertEqual(resolved["initial_number"]["text"], raw)
            self.assertEqual(resolved["number_check"]["text"], narrow)
        for rejected in (scan("24.", "24", "25"), scan("24.", "24", "24", .86),
                         scan("25", "24", "24"), scan("24a", "24", "24")):
            self.assertNotEqual(rejected["status"], "matched")
            self.assertNotIn("initial_number", rejected)
        db.execute("INSERT INTO chaos_cards VALUES('b','Stock Up','SOA','24★',NULL,NULL,NULL,NULL,NULL,NULL)")
        with patch("scanner.ocr._stamp_year", return_value=""), patch("scanner.ocr._silver_stamp", return_value=False):
            self.assertEqual(scan("24.", "24", "24")["reason"], "variant_evidence_required")
        db.execute("INSERT INTO chaos_cards VALUES('c','Example','SOA','RO024',NULL,NULL,NULL,NULL,NULL,NULL)")
        self.assertNotIn("initial_number", scan("RO024", "R0024", "0024"))

    def test_reprint_mark_requires_clear_footer(self):
        from scanner.ocr import _list_mark
        image = face()
        image[871:913, 10:40] = 12
        image[876:886, 44:78] = 232
        self.assertIs(_list_mark(image), False)
        cv.fillConvexPoly(image, np.int32([[15, 878], [35, 878], [25, 904]]), (236, 236, 236))
        self.assertIs(_list_mark(image), True)
        image[871:913, 10:40] = 210
        self.assertIsNone(_list_mark(image))
        image[871:913, 10:91] = 12
        self.assertIsNone(_list_mark(image))

    def test_replay_separates_identical_copies_and_drains_ocr(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from scanner.replay import replay
        from scanner.staging import Batch
        with TemporaryDirectory() as folder:
            batch = Batch(Path(folder) / "sequence.scan.sqlite3")
            reader = Mock()
            reader.identify.return_value = {"status": "matched"}
            frame = scene(face())
            empty = mat()
            frames = [frame] * 8 + [empty] * 5 + [frame] * 8
            counts = replay(((i*50, f) for i, f in enumerate(frames)), batch, reader, mat=empty)
            self.assertEqual(counts["queued"], 2)
            self.assertEqual([r["status"] for r in batch.results()], ["identified", "identified"])

    def test_weak_title_is_held_for_review(self):
        reader = self.make_reader([[("StockUp", .5), ("U0024", .99), ("SOA·EN", .98)]])
        result = reader.identify(face())
        self.assertEqual(result["reason"], "weak_ocr")

    def test_second_read_clarifies_only_consistent_evidence(self):
        weak = [("Stock Up", .51), ("U0024", .99), ("SOA·EN", .99)]
        clear = [("Stock Up", .95), ("U0024", .99), ("SOA·EN", .99)]
        reader = self.make_reader([weak, clear])
        reader.index.lookup.side_effect = lambda reading, limit: dict(
            status="matched", candidate_count=1, reason="unique_identifiers",
            candidates=[dict(card_uuid="copy", name="Stock Up", conflicts=[])])
        result = reader.identify_pair(face(), face())
        self.assertEqual(result["status"], "matched")
        self.assertEqual(result["recovered_from"], "weak_ocr")
        reader.lines.side_effect = [weak, [("Stock Up", .95), ("U0027", .98), ("SOA·EN", .99)]]
        self.assertEqual(reader.identify_pair(face(), face())["status"], "review")
        reader.lines.side_effect = [clear]
        self.assertEqual(reader.identify_pair(face(), face())["status"], "matched")

    def test_video_rate_and_resume(self):
        from scanner.replay import video_frames
        class Source:
            n = 0

            def read(self):
                self.n += 1
                return self.n <= 60, self.n

            def get(self, prop):
                return self.n * 1000 / 30
        samples = list(video_frames(Source(), 30, 24))
        self.assertAlmostEqual(len(samples), 48, delta=1)
        self.assertEqual(samples, sorted(samples))

    def test_both_stamp_lines_must_be_clear(self):
        from scanner.ocr import _stamp_year
        sample = face()
        self.assertEqual(_stamp_year(sample, lambda _: [("20", .99), ("24", .97)]), "2024")
        for lines in ([("20", .99), ("24", .46)], [("20", .99), ("4", .99)], [("10", .99), ("24", .99)]):
            self.assertEqual(_stamp_year(sample, lambda _: lines), "")

    def test_upside_down(self):
        reader = self.make_reader([[("", 0)]*3, [("Stock Up", .96), ("U0024", .97), ("SOA·EN", .98)]])
        self.assertEqual(reader.identify(face())["rotation"], 180)


if __name__ == "__main__":
    unittest.main()
