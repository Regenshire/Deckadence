"""File names and release checks for Deckadence's local scanner models."""
import hashlib
import json
import os
from pathlib import Path
import sys


ARTWORK = "deckadence-artwork-v1.npz"
TITLES = "deckadence-titles-v1.npz"
STAMPS = "deckadence-stamps-v1.npz"
TREATMENT = "deckadence-art-treatment-v1.npz"
DETECTION = "deckadence-pp-ocrv4-detection.onnx"
RECOGNITION = "deckadence-pp-ocrv4-recognition.onnx"
BUNDLE_DIR = "scanner/models"
MANIFEST = "deckadence-models.json"

# Prior development filenames and upstream PP-OCRv4 filenames. The ONNX
# files are distributed unmodified under their Deckadence package names.
SOURCES = {
    ARTWORK: "scanner-visual-v1.npz",
    TITLES: "scanner-titles-v1.npz",
    STAMPS: "scanner-marks-v1.npz",
    TREATMENT: "scanner-treatment-v1.npz",
    DETECTION: "ch_PP-OCRv4_det_infer.onnx",
    RECOGNITION: "ch_PP-OCRv4_rec_infer.onnx",
}

# Baseline digests for the original six release inputs.
SHA256 = {
    ARTWORK: "d9c25602f9825a6533404eb614bd2ee2998629d113a4e95b48a34b2f9c27b8a7",
    TITLES: "a8b9ff4218a50cbb2a08a284f031f5c9fa64849a7a4c4ca1afe13c10eb8f5526",
    STAMPS: "5cdc24c70ad7213f264bc69d1f2e44b38779fd939f125cb8ca0f5c38f2b313aa",
    TREATMENT: "3af9d74a5fffc2bb033188ccec3d4db7ae711653121c98964ede731443f8b8ce",
    DETECTION: "d2a7720d45a54257208b1e13e36a8479894cb74155a5efe29462512d42f49da9",
    RECOGNITION: "48fc40f24f6d2a207a2b1091d3437eb3cc3eb6b676dc3ef9c37384005483683b",
}


def model_directory():
    """Use the versioned model directory unless a development override is set."""
    return Path(os.environ.get("DECKADENCE_SCANNER_MODELS") or Path(__file__).resolve().with_name("models"))


def model_path(name, cache=None):
    if getattr(sys, "frozen", False):
        return Path(sys._MEIPASS) / BUNDLE_DIR / name
    if name in (DETECTION, RECOGNITION):
        import rapidocr_onnxruntime
        return Path(rapidocr_onnxruntime.__file__).parent / "models" / SOURCES[name]
    if cache is None:
        cache = model_directory()
    current = cache / name
    previous = cache / SOURCES[name]
    return previous if not current.exists() and previous.is_file() else current


def digest(path):
    with Path(path).open("rb") as stream:
        result = hashlib.sha256()
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            result.update(chunk)
        return result.hexdigest()


def record_training(output):
    """Record the exact completed training output for the next release build."""
    output = Path(output)
    if output.name not in (ARTWORK, TITLES, STAMPS, TREATMENT):
        return
    receipt = output.with_suffix(".npz.sha256")
    temp = receipt.with_suffix(".tmp")
    temp.write_text(digest(output)+"\n", encoding="ascii")
    temp.replace(receipt)


def expected_digest(source, name, baseline):
    if name in (DETECTION, RECOGNITION):
        return baseline
    manifest = source.parent / MANIFEST
    # In a checkout, a completed training run supersedes the previous release.
    receipt = source.with_suffix(".npz.sha256")
    if not getattr(sys, "frozen", False) and source.name == name and receipt.is_file():
        return receipt.read_text(encoding="ascii").strip()
    if manifest.is_file() and source.name == name:
        return json.loads(manifest.read_text(encoding="utf8"))[name]
    return baseline


def release_files():
    """Return PyInstaller DATA entries for exactly the six approved models."""
    directory = model_directory()
    entries = []
    for name, expected in SHA256.items():
        source = model_path(name, directory)
        if not source.is_file():
            raise FileNotFoundError(f"Missing scanner model {source}. See docs/live-card-scanner.md.")
        if digest(source) != expected_digest(source, name, expected):
            raise ValueError(f"Unexpected scanner model {source}. Check the model and its training or release checksum.")
        entries.append((f"{BUNDLE_DIR}/{name}", str(source.resolve()), "DATA"))
    return entries


if __name__ == "__main__":
    # Check the chosen build interpreter before removing any previous output.
    import cv2, onnxruntime, pyclipper, rapidocr_onnxruntime
    from cheroot.ssl.builtin import BuiltinSSLAdapter
    from cryptography import x509
    print(f"Verified {len(release_files())} scanner models and the phone dependencies.")
