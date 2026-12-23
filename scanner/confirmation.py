"""Optional post-lookup confirmation from existing original Deckadence images.

prepare() and discover() are background work. compare() only touches the supplied
normalized camera crop and a bounded in-memory cache. It returns a separate set
of visual hints and cannot change the retrieval decision or prune alternatives.
"""
from collections import OrderedDict
from pathlib import Path
import re
from threading import Lock

import numpy as np
from PIL import Image, ImageFilter, ImageOps


_ORIGINAL = re.compile(r"^([0-9a-f-]{36})_(?:single|front)_.+\.(?:jpg|jpeg|png)$", re.I)


def _fingerprint(image):
    # Broad interior patch avoids the sleeve and the small footer. No inference of
    # exact printing or treatment from this feature, even for an almost exact match.
    if min(image.size) < 48:
        return None
    thumb = ImageOps.grayscale(image.resize((48, 68), Image.Resampling.BILINEAR))
    patch = thumb.crop((5, 11, 43, 36)).filter(ImageFilter.GaussianBlur(1.2))
    signal = np.asarray(patch, dtype=np.float32).flatten()
    if signal.std() < 5:
        return None
    signal -= signal.mean()
    return signal / np.linalg.norm(signal)


class ArtConfirmation:
    def __init__(self, folder=None, capacity=512):
        if folder is None:
            from paths import CHAOS_IMAGE_CACHE_DIR
            folder = CHAOS_IMAGE_CACHE_DIR
        self.folder = Path(folder).resolve()
        self.capacity = max(1, capacity)
        self._files = {}
        self._ready = OrderedDict()
        self._lock = Lock()

    def discover(self):
        """Index filenames only. Call off the capture thread, never per card."""
        try:
            for path in self.folder.iterdir():
                self.register(path.name)
        except OSError:
            return

    def register(self, filename):
        """Register a newly cached original. Accept a filename within the cache only."""
        match = _ORIGINAL.fullmatch(filename)
        if not match or Path(filename).name != filename:
            return
        uid = match[1].lower()
        with self._lock:
            self._files[uid] = filename
            self._ready.pop(uid, None)

    def prepare(self, result):
        """Decode shortlisted files only, outside the recognition loop."""
        for item in result["candidates"]:
            uid = item["card_uuid"].lower()
            with self._lock:
                filename = self._files.get(uid)
                if not filename or uid in self._ready:
                    continue
            try:
                path = self.folder / filename
                if path.is_symlink() or path.resolve().parent != self.folder:
                    continue
                with Image.open(path, formats=("PNG", "JPEG")) as image:
                    if image.width * image.height > 16000000:
                        continue
                    feature = _fingerprint(image)
            except (OSError, ValueError, Image.DecompressionBombError):
                continue
            if feature is not None:
                with self._lock:
                    if self._files.get(uid) == filename:
                        self._ready[uid] = feature
                        if len(self._ready) > self.capacity:
                            self._ready.popitem(last=False)

    def compare(self, result, crop):
        """Report positive support only. A missing or inconclusive comparison is neutral."""
        if not self._lock.acquire(blocking=False):
            return {}
        try:
            refs = {}
            for item in result["candidates"]:
                uid = item["card_uuid"].lower()
                if uid in self._ready:
                    self._ready.move_to_end(uid)
                    refs[uid] = self._ready[uid]
        finally:
            self._lock.release()
        if not refs:
            return {}
        reading = _fingerprint(crop)
        if reading is None:
            return {}
        similarities = {uid: float(np.dot(ref, reading)) for uid, ref in refs.items()}
        return {uid: round(min(1.0, value), 4) for uid, value in similarities.items() if value >= .88}
