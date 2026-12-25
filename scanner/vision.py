"""AI review for live camera captures. Neither art nor a fuzzy title certifies a printing."""
from collections import Counter, defaultdict
from difflib import SequenceMatcher
from functools import lru_cache
from pathlib import Path

import cv2 as cv
import numpy as np
from PIL import Image, ImageDraw, ImageFont

from .retrieval import Reading, _title, _trigrams
from .visual import load_model
from .models import DETECTION, STAMPS, TITLES, TREATMENT, model_path
from .corner import rank_printings
from .marks import model as mark_model
from .treatment import KINDS as TREATMENTS


@lru_cache(maxsize=3)
def detector(side):
    from rapidocr_onnxruntime.ch_ppocr_det import TextDetector

    weights = model_path(DETECTION)
    return TextDetector(dict(model_path=str(weights), intra_op_num_threads=4, inter_op_num_threads=1,
                             use_cuda=False, use_dml=False, limit_side_len=side, limit_type="min",
                             mean=[.5]*3, std=[.5]*3, thresh=.25, box_thresh=.42,
                             unclip_ratio=1.55, use_dilation=True, score_mode="fast", max_candidates=380))


def _lines(image, retry=0):
    """Find title-sized lines across the photo, including a rotated card."""
    h, w = image.shape[:2]
    if not .45 < w/h < 1.6 or min(w, h) < 110:
        return
    if retry == 1:
        # Dim the reflected background of dark title bars. The detector
        # frequently splits white type into fragments under strong glare.
        image = cv.LUT(image, np.uint8(np.arange(256,dtype=np.float32)**2 / 255))
    elif retry == 2:
        image = cv.cvtColor(cv.cvtColor(image, cv.COLOR_BGR2GRAY), cv.COLOR_GRAY2BGR)
    boxes, _ = detector((864,576,1088)[retry])(image)
    if boxes is None:
        return
    for turn in (0, 180):
        lines = []
        for box in boxes:
            box = np.float32(box)
            if turn:
                box = np.float32([w-1, h-1]) - box[[2,3,0,1]]
            x, y = box.mean(axis=0)
            width = np.linalg.norm(box[0]-box[1])
            height = np.linalg.norm(box[0]-box[3])
            if (.025*h <= y <= .34*h and box[0,0] < .44*w and x < .67*w
                    and .010*h < height < .10*h and width > max(.06*w, 1.45*height)
                    and abs(box[1,1]-box[0,1]) < .38*width):
                lines.append(box)
        # Short gaps within a title often cause a second detection.
        lines.sort(key=lambda b: b[0,0])
        joined = []
        for box in lines:
            if joined:
                left = joined[-1]
                height = np.linalg.norm(left[0]-left[3])
                gap = box[0]-left[1]
                if -.65*height < gap[0] < 1.4*height and abs(gap[1]) < height*.52:
                    left[[1,2]] = box[[1,2]]
                    continue
            joined.append(box)
        for box in sorted(joined, key=lambda b: (b.mean(0)[1] / h + b[0,0] / w
                                                 - (b[1,0]-b[0,0]) / w * .35))[:2]:
            yield turn, box


def _zoom(image, box):
    """Rectify the detected title directly from the native capture, then enlarge it."""
    w = round(np.linalg.norm(box[0]-box[1]))
    h = round(np.linalg.norm(box[1]-box[2]))
    pad = round(h * .23)
    dest = np.float32([[-1,-1],[w+1,-1],[w+1,h+1],[-1,h+1]]) + pad
    return cv.warpPerspective(image, cv.getPerspectiveTransform(box, dest), (w+2*pad, h+2*pad),
                              flags=cv.INTER_CUBIC, borderMode=cv.BORDER_REPLICATE)


def _views(line):
    yield line
    # An individual channel can retain contrast where foil is reflecting
    # colored light. Use the original pixels for each independent reread.
    for raw in (cv.cvtColor(line, cv.COLOR_BGR2GRAY), line[:, :, 0], line[:, :, 2]):
        lo, hi = np.percentile(raw, [3, 92])
        mono = np.uint8(np.clip((raw.astype(np.float32)-lo)*255/max(hi-lo, 20), 0, 255))
        if mono.mean() < 125:
            mono = 255-mono
        large = cv.resize(mono, None, fx=2, fy=2, interpolation=cv.INTER_CUBIC)
        detail = cv.addWeighted(large, 1.6, cv.GaussianBlur(large, (0,0), 2.8), -.6, 0)
        yield cv.cvtColor(mono, cv.COLOR_GRAY2BGR)
        yield cv.cvtColor(detail, cv.COLOR_GRAY2BGR)


@lru_cache(maxsize=1)
def _font():
    from paths import get_static_dir
    path = Path(get_static_dir()) / "fonts" / "BelerenProxy-Bold.ttf"
    return ImageFont.truetype(str(path), 32) if path.is_file() else None


@lru_cache(maxsize=1024)
def _stamp(name):
    font = _font()
    if not font or len(name) > 110:
        return None
    l, t, r, b = font.getbbox(name)
    img = Image.new("L", (r-l+2,b-t+2))
    ImageDraw.Draw(img).text((1-l,1-t), name, font=font, fill=255)
    return np.asarray(img)


def _letter_shape(line, name):
    """Check a candidate's typeset silhouette against the photographed line.
    Uses the bundled face, including for cards whose illustration is unavailable.
    """
    template = _stamp(name)
    if template is None or min(template.shape)<4:
        return 0
    gray = cv.cvtColor(line, cv.COLOR_BGR2GRAY)
    factor = 42./gray.shape[0]
    gray = cv.resize(gray, None, fx=factor, fy=factor)
    mask = cv.GaussianBlur(gray.astype(np.float32), (0,0), 4.) - gray
    h, w = mask.shape
    best = 0
    for scale in (.82, .86, .90, .94, .98):
        dw = round(w*scale)
        dh = round(dw*template.shape[0]/template.shape[1])
        if dh>h*.9 or dh<12:
            continue
        stamp = cv.resize(template, (dw,dh), interpolation=cv.INTER_AREA).astype(np.float32)
        stamp = cv.GaussianBlur(stamp, (0,0), 1.05)
        stamp -= cv.GaussianBlur(stamp, (0,0), 4.)
        m = cv.matchTemplate(mask, stamp, cv.TM_CCOEFF_NORMED)
        best = max(best, float(np.abs(m).max()))
    return best


def _compact(name):
    return _title(name).replace(" ", "")


class VisionReader:
    """An optional, independent source of review candidates for CameraReader."""

    def __init__(self, reader, model, database=None):
        self.database = database
        self.reader = reader
        self.model = load_model(model)
        self.mark_model = mark_model(model_path(STAMPS, Path(model).parent))
        self.treatment_model = mark_model(model_path(TREATMENT, Path(model).parent), TREATMENTS)
        self.title_model = load_model(model_path(TITLES, Path(model).parent))
        self.names = {}
        self.aliases = {}
        self.printings = defaultdict(list)
        self.grams = defaultdict(list)
        # Reprints and both faces often repeat the same title. Normalize
        # each distinct spelling once while building this in-memory index.
        seen = set()
        for card in reader.index._cards:
            self.names[card.uuid] = card.name
            self.printings[card.name].append(card)
            for name in (card.name, *card.name.split(" // "), *card.aliases):
                if name not in seen:
                    self.aliases.setdefault(_compact(name), name)
                    seen.add(name)
        for alias in self.aliases:
            for gram in _trigrams(alias):
                self.grams[gram].append(alias)

    def _shortlist(self, readings, extra):
        keys = set()
        for text, score in readings:
            key = _compact(text)
            if score >= .48 and len(key) >= 4:
                keys.add(key)
        if not keys:
            return []
        shortlist = set(_compact(n) for n in extra)
        for key in sorted(keys):
            counts = Counter()
            for gram in sorted(_trigrams(key)):
                counts.update(self.grams.get(gram, ()))
            shortlist.update(k for k, _ in counts.most_common(55))
        best = []
        for name in sorted(shortlist):
            if name not in self.aliases:
                continue
            score = max(SequenceMatcher(None, text, name, autojunk=False).ratio() for text in keys)
            if score >= .5:
                best.append((score, self.aliases[name]))
        return sorted(best, reverse=True)[:18]

    def _art(self, image):
        if not self.model:
            return {}
        h,w = image.shape[:2]
        views = [image[round(h*pad):round(h*(1-pad)), round(w*pad):round(w*(1-pad))]
                 for pad in (0, .035, .075, .11, .15, .19, .23)]
        scores = {}
        for uid, score, idx in self.model.suggest(views+[v[::-1,::-1] for v in views]):
            if uid in self.names and score >= .60:
                scores.setdefault(self.names[uid], (score, uid, idx>=len(views)))
        return scores

    def rank(self, image):
        art = self._art(image)
        ranked = {}
        for attempt in range(3):
            for turn, box in _lines(image, attempt):
                line = _zoom(image if not turn else image[::-1,::-1], box)
                # The title encoder can suggest names even when every
                # character-level transcription is wrong or missing.
                titles = dict(self.title_model.titles(line)) if self.title_model else {}
                readings = self.reader.lines(list(_views(line)))
                suggestions = {name: score for score, name in self._shortlist(readings, art)}
                for name, score in titles.items():
                    if score >= .56 and _compact(name) in self.aliases:
                        suggestions.setdefault(name, 0)
                for name, spelling in suggestions.items():
                    shape = _letter_shape(line, name)
                    support = art.get(name, (0,))[0]
                    title = titles.get(name, 0)
                    score = .55*max(spelling, title) + .45*shape + max(0, support-.6)*.65
                    if title >= .62 and spelling >= .56:
                        score += .06
                    if score > ranked.get(name, (0,))[0]:
                        gap = title - max((v for k,v in titles.items() if k != name), default=0)
                        title_agrees = title >= .72 and gap >= .06 and spelling >= .60
                        top = float(box[:,1].mean()/image.shape[0])
                        ranked[name] = (score, spelling, shape, support, turn, top, title_agrees)
                if ranked and max(ranked.values())[0] >= .70:
                    break
            if ranked:
                best = sorted(ranked.values(), reverse=True)[:2]
                lead = best[0][0]
                # The first scale can return just a fragment of a glossy title.
                # Try the other scales before settling on a near tie.
                if lead >= .74 or (lead >= .66 and (len(best)==1 or lead-best[1][0] >= .055)):
                    break
        return sorted(((s, name) for name, s in ranked.items()), reverse=True), art

    def review(self, photo, original):
        """Return name-level assistance. Retain the strict reader's decisions."""
        if original["status"] in ("matched", "provisional"):
            # A persuasive visual disagreement should be seen before import.
            if self.model and original["candidates"]:
                support = self._art(photo)
                if support:
                    top = next(iter(support))
                    if (support[top][0] >= .86 and original["candidates"][0]["name"] not in support):
                        return dict(original, status="review", reason="conflicting_visual_evidence")
            return original
        ranked, art = self.rank(photo)
        # An isolated digit on the table does not identify a card.
        no_identity = all(
            set(item["matches"]) <= {"number", "padded_number"}
            and "similar_name" not in item["uncertain"] for item in original["candidates"]
        )
        name = source = verified_printing = None
        turn, top = 0, .075
        if ranked:
            (score, spelling, shape, support, turn, top, title_agrees), guess = ranked[0]
            gap = score - (ranked[1][0][0] if len(ranked)>1 else 0)
            # A normalized name, visual letter shape and an illustration are
            # independent hints. Require separation from plausible runners-up.
            if (score >= .61 and (gap >= .045 or score >= .74)
                    and (title_agrees or shape >= .44 or spelling >= .83 or support >= .70)):
                name = guess
                source = "title_art" if support >= .70 else "title"
            elif (self.database and self.model and no_identity and guess in art
                  and spelling >= .60 and support >= .60 and bool(turn) == art[guess][2]):
                # A tiny or reflective title can give only a partial transcription.
                # If the artwork also suggested that title in the same orientation,
                # require a verified whole face and printing before using it.
                from .fast import printing_from_title
                upright = photo[::-1, ::-1] if turn else photo
                verified_printing = printing_from_title(self, upright, guess, top)
                if verified_printing:
                    name, source = guess, "title_art"
        if not name and art:
            first, *others = art
            strength, _, upside_down = art[first]
            runner = art[others[0]][0] if others else 0
            if strength >= .86 and strength-runner >= .09:
                name, source, turn = first, "art", 180 if upside_down else 0
        if (not name and self.database and self.model and original.get("reason") == "uncertain_text"
                and not original.get("footer", {}).get("set_code")
                and not original.get("footer", {}).get("collector_number")
                and original.get("ocr", {}).get("title", {}).get("score", 0) >= .75):
            # A fuzzy title alone can put an art card before the playable
            # printing. Check the actual face when there is just one plausible
            # front title and no conflicting set or collector evidence.
            from .fast import printing_from_title
            names = {item["name"] for item in original["candidates"]
                     if not item["conflicts"] and "similar_name" in item["uncertain"]}
            if len({n.split(" // ")[0] for n in names}) == 1:
                turn = original.get("rotation", 0)
                upright = photo[::-1, ::-1] if turn else photo
                for n in sorted(names, key=len):
                    verified_printing = printing_from_title(self, upright, n, top)
                    if verified_printing:
                        name, source = n, "title"
                        break
        if not name:
            if original["candidates"] and no_identity:
                return dict(original, status="unresolved", candidates=[], candidate_count=0)
            return original

        # Query all local printings, including uncached variants. A cached
        # illustration can belong to many printings, even across expansions.
        found = self.reader.index.lookup(Reading(name=name), limit=20)
        if not found["candidates"]:
            return original
        prior = original["candidates"]
        same = [item for item in found["candidates"] if item["name"] == name]
        related = {item["card_uuid"] for item in found["candidates"]}
        # lookup() intentionally limits the ordinary text shortlist to 20.
        # Visual comparison must cover even the last printing of a basic land.
        for card in self.printings.get(name, ()):
            if card.uuid not in related:
                same.append(dict(card_uuid=card.uuid, name=name, set_code=card.code,
                                 collector_number=card.number, layout=card.layout, matches=["name"],
                                 conflicts=[], uncertain=[]))
                related.add(card.uuid)
        from_prior = [item for item in prior if item["card_uuid"] in related
                      and not item["conflicts"] and
                      set(item["matches"]).intersection({"number", "padded_number", "set_code", "symbol"})]
        layout = {"title": top}
        if self.database and len(same) > 1:
            photo = photo[::-1,::-1] if turn else photo
            support = self.model.compare(photo, same) if self.model else {}
            clues = {item["card_uuid"]: item["matches"] for item in prior if not item["conflicts"]}
            same = rank_printings(photo, self.database, same, top, support, clues, layout,
                                  self.mark_model, from_prior, self.treatment_model)
            if (self.model and source in ("title", "title_art") and not from_prior
                    and not layout.get("mark") and same and set(same[0]["matches"]) <= {"name"}):
                from .fast import printing_from_title
                # Keep the recognized title and every alternative. Only promote
                # an edition when the face and printed details agree.
                printing = verified_printing or printing_from_title(self, photo, name, top)
                if printing:
                    same.sort(key=lambda item: item["card_uuid"] != printing)
                elif source == "title" and "footer" not in layout:
                    # A name-only search otherwise returns an arbitrary edition
                    # when all centered views miss the off-center artwork.
                    # Keep a name-only read separate from a printing match.
                    # Automatic cameras can try another frame without adding
                    # the alphabetical first set to the batch.
                    if (max(support.values(), default=0.) < .68
                            and not any(set(item).intersection({"artist", "release_year"})
                                        for item in clues.values())):
                        source = "title_only"
                    aligned = self.model.compare_at_title(photo, same, top)
                    ranked_art = sorted(aligned, key=aligned.get, reverse=True)
                    if ranked_art:
                        first = ranked_art[0]
                        runner = aligned[ranked_art[1]] if len(ranked_art) > 1 else 0.
                        if (aligned[first] >= .78 and aligned[first] - runner >= .09
                                and aligned[first] > support.get(same[0]["card_uuid"], 0)):
                            same.sort(key=lambda item: item["card_uuid"] != first)
                            source = "title_art"
        preferred = same[:1] if layout.get("mark") else []
        ordered = [*preferred, *from_prior, *same, *found["candidates"], *prior]
        unique = {}
        for item in ordered:
            unique.setdefault(item["card_uuid"], item)
        return dict(original, status="review", reason="visual_review", evidence=source,
                    candidates=list(unique.values()), candidate_count=len(unique),
                    rotation=turn, finish=None, layout=layout)

