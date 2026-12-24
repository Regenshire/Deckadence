"""Local comparison of visually similar editions. No printing or finish certification."""
from functools import lru_cache
from pathlib import Path

import numpy as np
from PIL import Image

KINDS = ("ordinary", "planeswalkerstamped", "datestamped", "list")
# Normalized relative to a 672 x 936 card. No name or collector number needed.
WINDOWS = ((12,349,250,573), (355,349,647,573), (0,828,108,936))


def kind(code, promos):
    if code == "PLST":
        return "list"
    for label in KINDS[1:3]:
        if label in (promos or ""):
            return label
    return "ordinary"


def patches(image, margin=False, windows=WINDOWS):
    width,height = image.size
    samples = []
    for x1,y1,x2,y2 in windows:
        if margin:
            dx,dy=(x2-x1)*.25,(y2-y1)*.25
            x1,x2,y1,y2=x1-dx,x2+dx,y1-dy,y2+dy
        box = (round(x1*width/672), round(y1*height/936),
               round(x2*width/672), round(y2*height/936))
        size = 96 if margin else 64
        patch = image.crop(box).convert("RGB").resize((size,size),Image.Resampling.BILINEAR)
        samples.append(np.asarray(patch))
    return np.concatenate(samples,axis=2)


@lru_cache(maxsize=2)
def model(filename, kinds=KINDS):
    from .visual import load_layers
    if not Path(filename).is_file():
        return None
    try:
        with np.load(filename,allow_pickle=False) as data:
            if int(data["version"]) != 1 or tuple(data["kinds"]) != kinds:
                return None
            return load_layers(data)
    except (OSError, ValueError, KeyError):
        return None


def scores(photos, layers, windows=WINDOWS):
    from .visual import forward
    values = forward([patches(im,windows=windows) for im in photos], layers)
    raw = np.exp(values-values.max(axis=1,keepdims=True))
    return raw / raw.sum(axis=1,keepdims=True)


def detect(photo, top, weights):
    """Return strong positive evidence only. A missed stamp is not evidence."""
    if weights is None or min(photo.shape[:2]) < 305 or not .035 < top < .13:
        return None
    image = Image.fromarray(photo[:,:,::-1])
    width,height = image.size
    # Require agreement after a slight change of framing.
    views = [image, image.crop((round(.008*width),round(.008*height),
                                round(.992*width),round(.992*height)))]
    chances = scores(views, weights)
    index = int(chances[0].argmax())
    if index and chances[:,index].min() >= .97:
        return KINDS[index]
    return None


def family(code, number, label):
    """Only compare variants of the same underlying printed set and number."""
    number = str(number)
    if label == "list" and "-" in number:
        return tuple(number.split("-",1))
    if label in KINDS[1:3] and code.startswith("P"):
        # Alternate-art promos can insert the stamp letter before a star
        # (e.g. PWAR 150s★). Keep the star on its matching WAR printing.
        base = number.removesuffix("★")
        if base[-1:].lower() in {"p", "s"}:
            return code[1:], base[:-1] + number[len(base):]
    return code,number


def prioritize(items, labels, photo, top, weights, layout):
    """Reorder review suggestions without dropping alternatives or changing status."""
    def item_kind(item):
        return labels.get(item["card_uuid"])
    def key(item):
        return family(item["set_code"],item["collector_number"],item_kind(item))
    if not items or not item_kind(items[0]) or weights is None:
        return items
    group = key(items[0])
    relatives = [item for item in items if item_kind(item) and key(item)==group]
    if len({item_kind(item) for item in relatives}) < 2:
        return items
    label = detect(photo,top,weights)
    proposed = [item for item in relatives if item_kind(item)==label]
    if len(proposed)!=1:
        return items
    if layout is not None:
        layout["mark"] = label
    return [proposed[0], *(item for item in items if item is not proposed[0])]

