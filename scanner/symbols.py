"""Small optional expansion-symbol reference index, independent of card artwork.

Input is an isolated symbol crop, not a full card. A similarity is a shape
comparison, never a probability. Only separated matches suggest set codes.
"""
from collections import defaultdict
from contextlib import closing
from io import BytesIO
import logging
from pathlib import Path
import sqlite3

import numpy as np
from PIL import Image, ImageFilter, ImageOps
from defusedxml import ElementTree


LOG = logging.getLogger(__name__)
SIZE = 40


def _render(svg):
    # Only render the simple local shape format used for set icons. Skip links,
    # styles and external resources rather than resolving anything during a scan.
    import cairosvg

    root = ElementTree.fromstring(svg)
    allowed = {"svg", "g", "path", "rect", "circle", "ellipse", "polygon", "defs", "mask"}
    for node in root.iter():
        if node.tag.split("}")[-1] not in allowed:
            raise ValueError("Unsupported set icon element")
        for key, value in node.attrib.items():
            if key.split("}")[-1] in ("href", "style", "base") or "url" in value.lower():
                raise ValueError("Unsupported set icon reference")
    png = cairosvg.svg2png(bytestring=svg, output_width=104, output_height=104)
    with Image.open(BytesIO(png)) as image:
        return image.convert("RGBA")


def _feature(crop):
    if min(crop.size) < 6:
        return None
    small = crop.convert("RGBA")
    small.thumbnail((160, 160))
    alpha = small.getchannel("A")
    if alpha.getextrema()[0] < 128:
        mask = np.asarray(alpha) >= 100
    else:
        # For a tight camera crop estimate the paper color from the perimeter.
        rgb = np.asarray(small.convert("RGB"), dtype=np.float32)
        edge = np.concatenate((rgb[0], rgb[-1], rgb[:, 0], rgb[:, -1]))
        distance = np.max(np.abs(rgb - np.median(edge, axis=0)), axis=2)
        mask = distance > max(25, float(np.percentile(distance, 98)) * 0.42)
    if mask.sum() < 15 or mask.mean() > .96:
        return None
    binary = Image.fromarray(mask.astype("uint8") * 255)
    shape = binary.crop(binary.getbbox())
    if min(shape.size) < 4:
        return None
    square = ImageOps.pad(shape, (SIZE, SIZE), method=Image.Resampling.LANCZOS)
    vec = np.asarray(square.filter(ImageFilter.GaussianBlur(0.8)), dtype=np.float32).flatten()
    norm = np.linalg.norm(vec)
    return vec / norm if norm else None


class SymbolIndex:
    """Render distinct SVGs once. Missing dependencies and unreadable icons are optional."""

    @classmethod
    def open(cls, database=None, static_dirs=None):
        import paths
        uri = Path(database or paths.DATABASE_PATH).resolve().as_uri() + "?mode=ro"
        if static_dirs is None:
            static_dirs = [Path(base) / "static" for base in (paths.RUNTIME_BASE_DIR, paths.BUNDLE_BASE_DIR)]
        with closing(sqlite3.connect(uri, uri=True)) as db:
            if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='sets'").fetchone():
                return cls(())
            rows = list(db.execute("SELECT set_code, local_icon_svg_path FROM sets WHERE local_icon_svg_path IS NOT NULL"))
        sources = []
        roots = [Path(directory).resolve() for directory in static_dirs]
        for code, relative in rows:
            if not code or not relative:
                continue
            for root in roots:
                try:
                    path = (root / relative).resolve()
                    if (path.is_relative_to(root) and path.suffix.lower() == ".svg"
                            and path.is_file() and path.stat().st_size <= 262144):
                        sources.append((code, path.read_bytes()))
                        break
                except (OSError, ValueError):
                    continue
        return cls(sources)

    def __init__(self, sources):
        unique = defaultdict(set)
        for code, svg in sources:
            unique[svg].add(code.upper())
        groups = defaultdict(set)
        for svg, codes in unique.items():
            try:
                feature = _feature(_render(svg))
            except (ImportError, OSError) as exc:
                LOG.warning("Set symbol renderer unavailable. Text lookup remains active. %s", exc)
                break
            except Exception as exc:
                LOG.debug("Ignoring unreadable icon for %s: %s", sorted(codes), exc)
                continue
            if feature is not None:
                groups[feature.tobytes()].update(codes)
        self.codes = [tuple(sorted(group)) for group in groups.values()]
        self._features = np.asarray([np.frombuffer(row, dtype=np.float32) for row in groups])

    def __len__(self):
        return len(self.codes)

    def compare(self, crop, limit=3):
        """Rank normalized silhouettes. Reject blank crops and poor matches."""
        if not self.codes:
            return []
        shape = _feature(crop)
        if shape is None:
            return []
        similarity = np.einsum("ij,j->i", self._features, shape)
        return [dict(codes=self.codes[i], similarity=round(min(float(similarity[i]), 1.0), 5))
                for i in np.argsort(-similarity)[:max(1, min(limit, 10))] if similarity[i] >= .72]

    def suggest(self, crop):
        """Conservative initial gates for isolated crops, subject to camera calibration."""
        hits = self.compare(crop)
        if not hits or hits[0]["similarity"] < .84:
            return ()
        if len(hits) > 1 and hits[0]["similarity"] - hits[1]["similarity"] < .025:
            return ()
        return hits[0]["codes"]
