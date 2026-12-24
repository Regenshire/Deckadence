"""Local illustration retrieval. This suggests identity, never finish or printing."""
from functools import lru_cache
import hashlib
from pathlib import Path

import cv2 as cv
import numpy as np


def illustration(card):
    h, w = card.shape[:2]
    art = card[round(.115*h):round(.547*h), round(.08*w):round(.92*w)]
    return cv.resize(art, (48, 48), interpolation=cv.INTER_AREA)[:, :, ::-1]


def load_layers(data):
    layers = []
    for i in range(5):
        weights = data[f"w{i}"]
        layers.append((weights.reshape(len(weights), -1), data[f"b{i}"]))
    return layers


def forward(patches,layers):
    # Stride-two convolution with the training batch norms folded into
    # the coefficients. Flatten in channel, row, column order throughout.
    x = np.float32(patches).transpose(0, 3, 1, 2) / 255
    if x.shape[1] == 1:
        for line in x[:, 0]:
            line -= cv.blur(line, (11,11), borderType=cv.BORDER_CONSTANT)
    axes = (1, 2, 3)
    x = (x - x.mean(axes, keepdims=True)) / (x.std(axes, keepdims=True) + .10)
    for weights, bias in layers[:-1]:
        n, channels, h, w = x.shape
        padded = np.pad(x, ((0,0), (0,0), (1,1), (1,1)))
        windows = np.lib.stride_tricks.sliding_window_view(padded, (4,4), axis=(2,3))
        windows = windows[:, :, ::2, ::2].transpose(0, 2, 3, 1, 4, 5)
        features = windows.reshape(-1, channels * 16) @ weights.T + bias
        x = np.maximum(features, 0).reshape(n, h//2, w//2, -1).transpose(0, 3, 1, 2)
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
            self.layers = load_layers(data)
            # New reference rows remain compatible across releases with the same weights.
            digest = hashlib.sha256()
            for weights, bias in self.layers:
                digest.update(weights.tobytes())
                digest.update(bias.tobytes())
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
        if not patches or max(p.std() for p in patches) < 7:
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

