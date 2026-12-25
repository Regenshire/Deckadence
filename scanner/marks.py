"""Local comparison of visually similar editions. No printing or finish certification."""
from functools import lru_cache
from pathlib import Path

import cv2 as cv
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


def detect(photo, top, weights, *, compare_ordinary=False, strong_corner=False, compare_date=False):
    """Only score ordinary when comparing already verified, near-tied faces."""
    if weights is None or min(photo.shape[:2]) < 175 or not .035 < top < .13:
        return None
    # Pillow copies a negative-stride array one channel at a time.
    image = Image.fromarray(cv.cvtColor(photo, cv.COLOR_BGR2RGB))
    width,height = image.size
    # Require agreement after a slight change of framing.
    views = [image, image.crop((round(.008*width),round(.008*height),
                                round(.992*width),round(.992*height)))]
    chances = scores(views, weights)
    index = int(chances[0].argmax())
    # A small binder crop must show the same stamp with high confidence
    # at both scales. A blurry absence of a mark is never evidence.
    size = min(width, height)
    threshold = .998 if size < 220 else .99 if size < 305 else .97
    # Only resolve a date on a known, nearly identical pair. The date
    # can be faint under a sleeve, but both views must still agree.
    if (compare_date and size >= 350 and chances[:, 2].min() >= .80
            and chances[:, 2].max() >= .90):
        return "datestamped"
    # At binder scale a faint date can disappear in reflected light. Only
    # retry a close ordinary/date pair when both original crops still see it.
    if (compare_date and size < 350 and chances[:, 2].min() >= .80
            and chances[:, 2].max() >= .90):
        lab = cv.cvtColor(photo, cv.COLOR_BGR2LAB)
        lab[:, :, 0] = cv.createCLAHE(2.5, (8, 8)).apply(lab[:, :, 0])
        enhanced = Image.fromarray(cv.cvtColor(lab, cv.COLOR_LAB2RGB))
        if scores([enhanced], weights)[0, 2] >= .97:
            return "datestamped"
    # The lower-right art patch has its own comparison with these two
    # exact printings. Require high confidence to displace that choice.
    if strong_corner and index in (0, 1):
        threshold = max(threshold, .995)
        if chances[:, index].min() < threshold:
            return None
    if compare_ordinary and size >= 305 and chances[:,0].min() >= .90:
        return KINDS[0]
    if compare_ordinary and size >= 305 and chances[:, 0].min() >= .82 and chances[:, 0].max() >= .88:
        # A stamp near the edge may be partially cropped. Verify its absence
        # on a slightly wider view before preferring a regular printing.
        dx, dy = round(.008 * width), round(.008 * height)
        wider = image.crop((-dx, -dy, width + dx, height + dy))
        if scores([wider], weights)[0, 0] >= .95:
            return KINDS[0]
    if index and chances[:,index].min() >= threshold:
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


def prioritize(items, labels, photo, top, weights, layout, *, close=(), strong_corner=False):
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
    close_kinds = {item_kind(c) for c in relatives if c["card_uuid"] in close}
    label = detect(photo, top, weights, compare_ordinary=bool(close), strong_corner=strong_corner,
                   compare_date={"ordinary", "datestamped"} <= close_kinds)
    proposed = [item for item in relatives if item_kind(item)==label]
    if len(proposed)!=1:
        return items
    if label == "ordinary":
        if items[0]["card_uuid"] not in close or proposed[0]["card_uuid"] not in close:
            return items
    elif layout is not None:
        layout["mark"] = label
    return [proposed[0], *(item for item in items if item is not proposed[0])]

