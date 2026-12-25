"""Local illustration retrieval. This suggests identity, never finish or printing."""
from functools import lru_cache
import hashlib
from pathlib import Path

import cv2 as cv
import numpy as np


def illustration(card):
    h, w = card.shape[:2]
    art = card[round(.115*h):round(.547*h), round(.08*w):round(.92*w)]
    # An upside-down NumPy view would force OpenCV's Python adapter
    # to copy the full crop one pixel at a time before every resize.
    if art.strides[0] < 0 and art.strides[1] < 0:
        small = cv.resize(art[::-1, ::-1], (48, 48), interpolation=cv.INTER_AREA)
        return cv.flip(small, -1)[:, :, ::-1]
    return cv.resize(art, (48, 48), interpolation=cv.INTER_AREA)[:, :, ::-1]


def load_layers(data, *, digest=None):
    layers = []
    for i in range(5):
        weights, bias = data[f"w{i}"], data[f"b{i}"]
        if digest is not None:
            # The index and saved corrections identify the on-disk weights.
            # A change in in-memory channel order must preserve that identity.
            digest.update(weights.tobytes())
            digest.update(bias.tobytes())
        if i < 4:
            # Move channels next to each other once, instead of rearranging
            # each input window on every camera frame.
            weights = weights.reshape(len(weights), -1, 16).transpose(0, 2, 1)
        layers.append((np.ascontiguousarray(weights).reshape(len(weights), -1), bias))
    return layers


def forward(patches,layers):
    # Stride-two convolution with the training batch norms folded into
    # the coefficients. Only the final projection expects channels first.
    x = np.float32(patches).transpose(0, 3, 1, 2) / 255
    if x.shape[1] == 1:
        for line in x[:, 0]:
            line -= cv.blur(line, (11,11), borderType=cv.BORDER_CONSTANT)
    axes = (1, 2, 3)
    x = (x - x.mean(axes, keepdims=True)) / (x.std(axes, keepdims=True) + .10)
    for weights, bias in layers[:-1]:
        n, channels, h, w = x.shape
        padded = np.zeros((n, h + 2, w + 2, channels), dtype=x.dtype)
        padded[:, 1:-1, 1:-1] = x.transpose(0, 2, 3, 1)
        windows = np.lib.stride_tricks.sliding_window_view(padded, (4, 4), axis=(1, 2))
        windows = windows[:, ::2, ::2].transpose(0, 1, 2, 4, 5, 3)
        features = windows.reshape(-1, channels * 16) @ weights.T
        features += bias
        np.maximum(features, 0, out=features)
        x = features.reshape(n, h//2, w//2, -1).transpose(0, 3, 1, 2)
    weights, bias = layers[-1]
    features = x.reshape(len(patches), -1) @ weights.T + bias
    return features


class Encoder:
    """Run the trained convolutional encoder without a runtime PyTorch dependency."""

    def __init__(self, filename):
        with np.load(filename, allow_pickle=False) as data:
            if int(data["version"]) != 1:
                raise ValueError("Unsupported illustration model")
            self.ids, self.vectors = data["ids"], data["vectors"]
            self.lookup = {str(uid):i for i,uid in enumerate(self.ids)}
            self.faces = None
            self.face_lookup = {}
            if "printing_v1" in data and "printing_ids" in data:
                from .details import LENGTH
                ids = data["printing_ids"]
                faces = data["printing_v1"]
                if faces.shape == (len(ids),LENGTH) and faces.dtype == np.uint8:
                    self.faces = faces
                    self.face_lookup = {uid.decode("ascii"):i for i,uid in enumerate(ids)}
            digest = hashlib.sha256()
            self.layers = load_layers(data, digest=digest)
            self.fingerprint = digest.hexdigest()

    def encode(self, patches):
        features = forward(patches,self.layers)
        return features / np.maximum(np.linalg.norm(features, axis=1, keepdims=True), 1e-9)

    def appearance(self, photo):
        """Compact descriptors for repeat matching and optional local corrections."""
        h,w = photo.shape[:2]
        if min(h,w) < 100:
            return None
        patches = [illustration(view[round(h*p):round(h*(1-p)), round(w*p):round(w*(1-p))])
                   for view in (photo,photo[::-1,::-1]) for p in (0,.055,.11,.165)]
        # Do not learn a blank, a solid sleeve, or a featureless shadow.
        textured = [cv.cvtColor(patch,cv.COLOR_RGB2GRAY).std() >= 14 for patch in patches]
        if not any(textured):
            return None
        features = self.encode(patches)
        features[~np.array(textured)] = 0
        return np.rint(features * 127).astype(np.int8).tolist()

    def compare(self, photo, items):
        """Score only available illustrations, with an inset for a loose guide."""
        ids = [item["card_uuid"] for item in items if item["card_uuid"] in self.lookup]
        if not ids:
            return {}
        h,w = photo.shape[:2]
        patches = [illustration(photo[round(h*p):round(h*(1-p)), round(w*p):round(w*(1-p))])
                   for p in (0, .035, .075, .11, .15, .19, .23)]
        bank = self.vectors[[self.lookup[uid] for uid in ids]]
        scores = bank @ self.encode(patches).T
        return {uid:float(value) for uid,value in zip(ids,scores.max(axis=1))}

    def compare_at_title(self, photo, items, top):
        """Locate artwork from the read title even when the card is off-center.

        The letter position anchors the vertical axis. Compare only pixels
        from the illustration, which may be intact above a cropped footer.
        """
        ids = [item["card_uuid"] for item in items if item["card_uuid"] in self.lookup]
        if not ids or not .02 < top < .40:
            return {}
        h, w = photo.shape[:2]
        samples = []
        for size in (.62, .74, .86, .96, 1.06):
            y = round(h * (top + .040 * size))
            end = round(h * (top + .472 * size))
            if end > h:
                continue
            for center in (.50, .42, .58):
                left = round(w * (center - .42 * size))
                right = round(w * (center + .42 * size))
                if left < 0 or right > w:
                    continue
                patch = cv.resize(photo[y:end, left:right], (48, 48), interpolation=cv.INTER_AREA)
                samples.append(patch[:, :, ::-1])
        if not samples:
            return {}
        bank = self.vectors[[self.lookup[uid] for uid in ids]]
        scores = bank @ self.encode(samples).T
        return {uid: float(value) for uid, value in zip(ids, scores.max(axis=1))}

    def titles(self, line, count=10):
        gray = cv.cvtColor(line, cv.COLOR_BGR2GRAY)
        mono = cv.resize(gray,(224,32),interpolation=cv.INTER_AREA)
        # Try light and dark titles. Color correction is intentionally local.
        low, high = np.percentile(mono,[5,95])
        if high - low < 12:
            return []
        ink = np.uint8(np.clip((mono-low)*255/(high-low),0,255))
        batch = np.array([ink,255-ink])[:, :, :, None]
        scores = (self.vectors @ self.encode(batch).T).max(axis=1)
        return [(str(self.ids[i]), float(scores[i])) for i in np.argsort(-scores)[:count]]

    def suggest(self, views, count=12):
        """Search multiple framings together. Report the best view per reference."""
        patches = [illustration(v) for v in views]
        if not any(p.std() >= 7 for p in patches):
            return []
        # Keep each reference sweep contiguous, including the reduction.
        scores = self.encode(patches) @ self.vectors.T
        peaks = scores.max(axis=0)
        count = min(count,len(peaks))
        if count <= 0:
            return []
        top = np.argpartition(peaks,-count)[-count:]
        top = top[np.argsort(-peaks[top])]
        return [(str(self.ids[i]), float(peaks[i]), int(scores[:,i].argmax())) for i in top]


@lru_cache(maxsize=2)
def load_model(path):
    path = Path(path)
    if path.is_file():
        try:
            return Encoder(path)
        except (OSError, ValueError, KeyError):
            import logging
            logging.getLogger(__name__).warning("Unreadable local scanner model %s", path.name)
    return None

