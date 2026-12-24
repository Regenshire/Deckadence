"""Identical input patches for training and incremental reference generation."""

import re

import numpy as np
from PIL import Image, ImageDraw

PATTERN = re.compile(r"^([0-9a-f-]{36})_(?:single|front)_.+\.(?:jpg|jpeg|png)$", re.I)


def patch(path):
    try:
        with Image.open(path) as im:
            if min(im.size) < 100 or im.width * im.height > 16000000:
                return None
            im.draft("RGB", (84, 117))
            # Matches the illustration window used at inference.
            w, h = im.size
            crop = im.crop((round(0.08 * w), round(0.115 * h), round(0.92 * w), round(0.547 * h)))
            return np.asarray(crop.convert("RGB").resize((48, 48), Image.Resampling.BILINEAR))
    except (OSError, ValueError, Image.DecompressionBombError):
        return None


def title_patch(font, name):
    x, y, r, b = font.getbbox(name)
    if r <= x or b <= y:
        return None
    line = Image.new("L", (r - x, b - y))
    ImageDraw.Draw(line).text((-x, -y), name, font=font, fill=255)
    line = line.resize((200, 20), Image.Resampling.BILINEAR)
    tile = np.zeros((32, 224, 1), np.uint8)
    tile[6:26, 12:212, 0] = np.asarray(line)
    return tile
