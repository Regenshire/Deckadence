"""Scanner-only metadata and physical finish checks, without any artwork cache."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import cv2 as cv
import numpy as np

from scanner import metadata
from scanner.finish import finish_evidence, printed_separator


class LocalMetadataTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.source = Path(directory.name) / "default-cards.jsonl"
        self.cache = self.source.with_name("scan.json")
        data = [
            dict(id="a", name="Name", flavor_name="New Name", finishes=["nonfoil", "foil"]),
            dict(id="b", name="Face", card_faces=[dict(printed_name="Alt Face")], finishes=["etched"]),
            dict(id="c", name="Rare", finishes=["foil", "other"]),
            dict(id="d", name="Common", finishes=["nonfoil"]),
        ]
        self.source.write_text("\n".join(json.dumps(row) for row in data), encoding="utf8")

    def test_offline_metadata_and_unknown_treatments(self):
        self.assertEqual(metadata.load(self.source, self.cache), {})
        report = metadata.build(self.source, self.cache)
        self.assertEqual(report["aliases"], 2)
        info = metadata.load(self.source, self.cache)
        self.assertEqual(info["a"], (("nonfoil", "foil"), ("New Name",)))
        self.assertEqual(info["b"], (("etched",), ("Alt Face",)))
        self.assertEqual(info["d"], (("nonfoil",), ()))
        self.assertNotIn("c", info)

    def test_artist_hints_are_optional_and_separate_from_printed_names(self):
        data = [dict(id="a", name="Card", frame="1993", artist="Jane Artist", finishes=["nonfoil"]),
                dict(id="b", name="Modern", frame="2015", artist="Another Artist", finishes=["foil"])]
        self.source.write_text("\n".join(json.dumps(row) for row in data), encoding="utf8")
        self.assertEqual(metadata.build(self.source, self.cache)["artists"], 1)
        credits = {}
        info = metadata.load(self.source, self.cache, artists=credits)
        self.assertEqual(info["a"], (("nonfoil",), ()))
        self.assertEqual(credits, {"a": "Jane Artist"})
        old = json.loads(self.cache.read_bytes())
        del old["artists"]
        self.cache.write_text(json.dumps(old))
        self.assertEqual(metadata.load(self.source, self.cache, artists={}), info)

    def test_changed_download_does_not_apply_stale_names_or_finishes(self):
        metadata.build(self.source, self.cache)
        saved = self.cache.read_bytes()
        self.source.write_text("broken", encoding="utf8")
        self.assertEqual(metadata.load(self.source, self.cache), {})
        with self.assertRaises(ValueError):
            metadata.build(self.source, self.cache)
        self.assertEqual(saved, self.cache.read_bytes())
        with self.assertRaises(ValueError):
            metadata.build(self.source, self.source)

    def test_corrupt_index_is_optional(self):
        self.cache.write_text("{", encoding="utf8")
        with self.assertLogs("scanner.metadata", "WARNING"):
            self.assertEqual(metadata.load(self.source, self.cache), {})


def footer(mark=None):
    image = np.zeros((936, 672, 3), dtype=np.uint8)
    ink = (240, 240, 240)
    for x in [44, 53, 62, 100, 110]:
        cv.rectangle(image, (x, 894), (x+4, 903), ink, -1)
    if mark == "bullet":
        cv.circle(image, (87, 899), 2, ink, -1)
    elif mark == "star":
        cv.line(image, (82, 899), (92, 899), ink, 2)
        cv.line(image, (87, 895), (87, 903), ink, 2)
    return image


def result(*allowed):
    return dict(status="matched", footer={"set_code": "ABC", "premium_marker": None},
                candidates=[dict(finishes=allowed)])


class FinishTests(unittest.TestCase):
    def test_shape_isolated_with_legible_surroundings(self):
        self.assertIsNone(printed_separator(footer()))
        self.assertEqual(printed_separator(footer("bullet")), "bullet")
        self.assertEqual(printed_separator(footer("star")), "star")
        missing = footer("star")
        missing[:, :75] = 0
        self.assertIsNone(printed_separator(missing))

    def test_printing_with_one_finish(self):
        self.assertEqual(finish_evidence(result("etched"), footer())["status"], "determined")
        self.assertEqual(finish_evidence(result("foil"), footer("bullet"))["reason"], "metadata_conflict")
        self.assertEqual(finish_evidence(result(), footer("star"))["status"], "unknown")

    def test_separator_is_a_hint_for_multiple_finishes(self):
        both = result("nonfoil", "foil")
        data = finish_evidence(both, footer("star"))
        self.assertEqual((data["status"], data["finish"]), ("suggested", "foil"))
        self.assertEqual(finish_evidence(both, footer("bullet"))["finish"], "nonfoil")
        self.assertEqual(finish_evidence(both, footer())["status"], "unknown")
        options = result("nonfoil", "foil", "etched")
        self.assertEqual(finish_evidence(options, footer("star"))["reason"], "multiple_premium_treatments")

    def test_weak_ocr_marker_alone_cannot_suggest_a_finish(self):
        either = result("nonfoil", "foil")
        either["footer"]["premium_marker"] = True
        either["ocr"] = {"set_line": {"score": .85}}
        self.assertEqual(finish_evidence(either, footer())["status"], "unknown")
        either["ocr"]["set_line"]["score"] = .96
        self.assertEqual(finish_evidence(either, footer())["finish"], "foil")

    def test_disagreements_and_unresolved_printing_never_assign_finish(self):
        either = result("nonfoil", "foil")
        evidence = finish_evidence(either, footer("bullet"), footer("star"))
        self.assertEqual(evidence["reason"], "inconsistent_separator")
        self.assertIsNone(evidence["finish"])
        either["footer"]["premium_marker"] = True
        self.assertEqual(finish_evidence(either, footer("bullet"))["status"], "review")
        either["status"] = "review"
        self.assertIsNone(finish_evidence(either, footer("star"))["finish"])
        self.assertNotIn("finish", either)


if __name__ == "__main__":
    unittest.main()
