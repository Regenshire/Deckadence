"""Scanner packaging checks that do not depend on the developer's model cache."""
import hashlib
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

from scanner import models


class ScannerModelsTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.cache = self.root / "cache"
        self.cache.mkdir()

    def test_existing_checkout_and_new_training_names(self):
        for name in (models.ARTWORK, models.TITLES, models.STAMPS, models.TREATMENT):
            previous = self.cache / models.SOURCES[name]
            previous.touch()
            self.assertEqual(models.model_path(name, self.cache), previous)
            current = self.cache / name
            current.touch()
            self.assertEqual(models.model_path(name, self.cache), current)
            with patch.dict(os.environ, DECKADENCE_SCANNER_MODELS=str(self.cache)):
                self.assertEqual(models.model_path(name), current)

    def test_ocr_uses_upstream_weights_in_source(self):
        from types import SimpleNamespace
        package = SimpleNamespace(__file__=str(self.root / "__init__.py"))
        with patch.dict(sys.modules, rapidocr_onnxruntime=package):
            for name in (models.DETECTION, models.RECOGNITION):
                self.assertEqual(models.model_path(name), self.root / "models" / models.SOURCES[name])

    def test_release_only_reads_six_bundled_files(self):
        self.assertEqual(set(models.SHA256), set(models.SOURCES))
        self.assertEqual(len(models.SHA256), 6)
        with patch.object(sys, "frozen", True, create=True), \
                patch.object(sys, "_MEIPASS", str(self.root), create=True), \
                patch.dict(os.environ, DECKADENCE_SCANNER_MODELS=str(self.cache)):
            for name in models.SHA256:
                self.assertTrue(name.startswith("deckadence-"))
                (self.cache / name).touch()
                self.assertEqual(models.model_path(name, self.cache), self.root / "scanner/models" / name)

    def test_release_excludes_unrelated_files_and_rejects_bad_inputs(self):
        files = {name: self.cache / name for name in models.SHA256}
        expected = {}
        for name, path in files.items():
            path.write_bytes(name.encode())
            expected[name] = hashlib.sha256(name.encode()).hexdigest()
        (self.cache / "private.jpg").touch()
        (self.cache / "deckadence-experiment.npz").touch()
        with patch.object(models, "SHA256", expected), \
                patch.object(models, "model_path", side_effect=lambda name, cache: files[name]):
            entries = models.release_files()
            self.assertEqual(entries, [(f"scanner/models/{n}", str(p.resolve()), "DATA")
                                       for n, p in files.items()])
            files[models.ARTWORK].write_bytes(b"wrong model")
            with self.assertRaisesRegex(ValueError, "Unexpected scanner model"):
                models.release_files()
            files[models.ARTWORK].unlink()
            with self.assertRaisesRegex(FileNotFoundError, "Missing scanner model"):
                models.release_files()
