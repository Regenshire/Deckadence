"""Build an optional offline illustration matcher. Requires PyTorch only to train.

Run from the Deckadence root with python -m scanner.train_visual. Only original
cache files are training examples. Camera frames never enter the training set.
The resulting file contains network weights, embeddings and local printing IDs.
"""
from argparse import ArgumentParser
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import os
import re
import time

import numpy as np
from PIL import Image

PATTERN = re.compile(r"^([0-9a-f-]{36})_(?:single|front)_.+\.(?:jpg|jpeg|png)$", re.I)


def patch(path):
    try:
        with Image.open(path) as im:
            if min(im.size) < 100 or im.width * im.height > 16000000:
                return None
            im.draft("RGB", (84, 117))
            # Matches the illustration window used at inference.
            w, h = im.size
            crop = im.crop((round(.08*w), round(.115*h), round(.92*w), round(.547*h)))
            return np.asarray(crop.convert("RGB").resize((48, 48), Image.Resampling.BILINEAR))
    except (OSError, ValueError, Image.DecompressionBombError):
        return None


def prepare(folder, workers):
    files = {p.name[:36]:p for p in sorted(folder.iterdir()) if PATTERN.fullmatch(p.name)}
    images = np.empty((len(files), 48, 48, 3), np.uint8)
    keys = []
    with ThreadPoolExecutor(max_workers=workers) as pool:
        for i, (uid, img) in enumerate(zip(files, pool.map(patch, files.values()))):
            if img is not None:
                images[len(keys)] = img
                keys.append(uid)
            if not i % 10000:
                print("References read", i, "/", len(files), flush=True)
    return np.array(keys), images[:len(keys)]


def titles(database, font_file):
    """Build synthetic name strips for the entire library, regardless of cached art."""
    from PIL import ImageDraw, ImageFont
    import sqlite3
    from contextlib import closing

    font = ImageFont.truetype(str(font_file), 36)
    with closing(sqlite3.connect(database.resolve().as_uri()+"?mode=ro", uri=True)) as db:
        names = {name for (value,) in db.execute("SELECT DISTINCT card_name FROM chaos_cards")
                 if value for name in value.split(" // ") if 3 <= len(name) <= 70}
    keys, images = [], []
    for name in sorted(names):
        x,y,r,b = font.getbbox(name)
        if r <= x or b <= y:
            continue
        line = Image.new("L", (r-x,b-y))
        ImageDraw.Draw(line).text((-x,-y), name, font=font, fill=255)
        line = line.resize((200,20), Image.Resampling.BILINEAR)
        tile = np.zeros((32,224,1), np.uint8)
        tile[6:26,12:212,0] = np.asarray(line)
        keys.append(name)
        images.append(tile)
    return np.array(keys), np.array(images)


def train(keys, images, output, epochs, batch):
    import torch
    from torch import nn
    import torch.nn.functional as F
    from torch.nn.utils.fusion import fuse_conv_bn_eval

    if len(images) < batch * 2:
        raise ValueError("Not enough local reference images to train and validate.")
    torch.manual_seed(127)
    device = "cuda" if torch.cuda.is_available() else "cpu"
    torch.set_float32_matmul_precision("high")
    print("Training on", device, "with", len(keys), "local samples", flush=True)
    # Instance discrimination. A perturbed view must find its own reference
    # among the other illustrations in its minibatch.
    text = images.shape[-1] == 1
    layers = []
    for c_in, c_out in [(images.shape[-1], 32), (32, 64), (64, 96), (96, 96)]:
        layers.extend([nn.Conv2d(c_in, c_out, 4, 2, 1, bias=False),
                       nn.BatchNorm2d(c_out), nn.ReLU()])
    model = nn.Sequential(*layers, nn.Flatten(), nn.Linear(96 * (images.shape[1]//16) * (images.shape[2]//16), 128))
    model.to(device, memory_format=torch.channels_last)
    data = torch.as_tensor(images, device=device).permute(0, 3, 1, 2).float() / 255
    optim = torch.optim.AdamW(model.parameters(), lr=.002)
    steps = (len(data)-batch)//batch
    schedule = torch.optim.lr_scheduler.OneCycleLR(optim, .003, epochs=epochs, steps_per_epoch=steps)
    labels = torch.arange(batch, device=device)

    def perturb(x):
        n = x.size(0)
        def noise(*dims):
            return torch.rand(n, *dims, device=device) * 2 - 1
        if text:
            affine = torch.stack([1 + .115*noise(), .012*noise(), .075*noise(),
                                  .21*noise(), 1 + .26*noise(), .20*noise()], 1)
            grid = F.affine_grid(affine.view(n,2,3), x.shape, align_corners=False)
            x = F.grid_sample(x, grid, align_corners=False)
            # Reduce glyph detail as in an out-of-focus camera, vary the
            # foreground against a noisy and unevenly illuminated title bar.
            blur = F.avg_pool2d(x, 5, stride=1, padding=2)
            x = torch.lerp(x, blur, noise(1,1,1)*.6+.7)
            blur = F.avg_pool2d(x, 7, stride=1, padding=3)
            x = torch.lerp(x, blur, noise(1,1,1)*.52+.48)
            x = x * (1 + .38*F.interpolate(noise(1,2,5),size=(32,224),mode="bilinear"))
            return x + torch.randn_like(x)*.065
        angle = .115 * noise()
        scale = 1 + .11 * noise()
        a, b = angle.cos() * scale, angle.sin() * scale
        affine = torch.stack([a, b * .72, .17 * noise(),
                              -b * 1.34, a + .045 * noise(), .24 * noise()], 1)
        grid = F.affine_grid(affine.view(n, 2, 3), x.shape, align_corners=False)
        x = F.grid_sample(x, grid, padding_mode="border", align_corners=False)
        x = x * (1 + noise(3, 1, 1) * .30 + noise(1, 1, 1) * .35)
        x = x + noise(1, 1, 1) * .17 + noise(3, 1, 1) * .055
        x = x + F.interpolate(noise(3, 2, 2), size=(48, 48), mode="bilinear") * .13
        return (x + torch.randn_like(x) * .025).clamp(0, 1)

    def embed(x):
        if text:
            x = x - F.avg_pool2d(x,11,stride=1,padding=5)
        x = (x-x.mean((1,2,3), keepdim=True)) / (x.std((1,2,3), correction=0, keepdim=True) + .10)
        return F.normalize(model(x.contiguous(memory_format=torch.channels_last)).float(), dim=1)

    def similarity(x):
        left, right = embed(torch.cat((x, perturb(x)))).chunk(2)
        return (left @ right.T) / .055

    holdout = data[-batch:]
    for epoch in range(epochs):
        start = time.monotonic()
        model.train()
        order = torch.randperm(len(data)-batch, device=device)[:steps * batch]
        for ids in order.view(-1, batch):
            optim.zero_grad(set_to_none=True)
            with torch.autocast(device, dtype=torch.bfloat16, enabled=device=="cuda"):
                logits = similarity(data[ids])
                loss = (F.cross_entropy(logits, labels) + F.cross_entropy(logits.T, labels)) * .5
            loss.backward()
            optim.step()
            schedule.step()
        model.eval()
        with torch.no_grad():
            correct = (similarity(holdout).argmax(0) == labels).sum().item()
        print(f"Epoch {epoch+1} / {epochs}, held-out augmented pairs {correct}/{batch}, "
              f"{time.monotonic()-start:.1f}s", flush=True)

    with torch.no_grad():
        vectors = torch.cat([embed(x).cpu() for x in data.split(batch)]).numpy()
    weights = dict(ids=keys, vectors=vectors, version=np.array(1))
    for i, j in enumerate([0, 3, 6, 9, 13]):
        layer = model[j] if j == 13 else fuse_conv_bn_eval(model[j], model[j+1])
        weights[f"w{i}"] = layer.weight.detach().cpu().numpy()
        weights[f"b{i}"] = layer.bias.detach().cpu().numpy()
    output.parent.mkdir(parents=True, exist_ok=True)
    tmp = output.with_suffix(".tmp.npz")
    np.savez(tmp, **weights)
    os.replace(tmp, output)
    print("Saved", output)


if __name__ == "__main__":
    from .models import ARTWORK, TITLES
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--cache", type=Path, default=Path("data/chaos_image_cache"))
    parser.add_argument("--output", type=Path, default=Path("data/cache") / ARTWORK)
    parser.add_argument("--titles", action="store_true")
    parser.add_argument("--epochs", type=int, default=12)
    parser.add_argument("--batch", type=int, default=512)
    parser.add_argument("--workers", type=int, default=6)
    args = parser.parse_args()
    if args.titles:
        samples = titles(Path("cards.db"), Path("static/fonts/BelerenProxy-Bold.ttf"))
        output = args.output.with_name(TITLES)
    else:
        samples = prepare(args.cache, args.workers)
        output = args.output
    train(*samples, output, args.epochs, args.batch)

