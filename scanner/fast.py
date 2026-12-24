"""Fast first pass for a live camera. A visual suggestion always remains editable."""

import cv2 as cv
import numpy as np

from .camera import _quad, _refine
from .details import REGIONS, _rect, lookup, unpack
from .marks import family, prioritize


def texture_count(frame):
    """Count distinct points of detail, excluding long edges on an empty sleeve."""
    sample = cv.resize(frame, (224, 312), interpolation=cv.INTER_AREA)
    gray = cv.cvtColor(sample, cv.COLOR_BGR2GRAY)
    points = cv.goodFeaturesToTrack(gray, 100, 0.012, 5, blockSize=5)
    return 0 if points is None else len(points)


def edge_outline(frame):
    """Try contiguous borders when a shadow or glare changes the mat color."""
    scale = min(1.0, 600 / max(frame.shape[:2]))
    small = cv.resize(frame, None, fx=scale, fy=scale, interpolation=cv.INTER_AREA)
    h, w = small.shape[:2]
    gray = cv.cvtColor(small, cv.COLOR_BGR2GRAY)
    edges = cv.Canny(cv.GaussianBlur(gray, (5, 5), 1.0), 18, 53)
    mask = cv.morphologyEx(edges, cv.MORPH_CLOSE, np.ones((5, 5), np.uint8))
    contours, _ = cv.findContours(mask, cv.RETR_EXTERNAL, cv.CHAIN_APPROX_NONE)
    large = [c for c in contours if cv.contourArea(c) > 0.075 * h * w]
    if len(large) == 1:
        c = large[0]
        quad = _quad(c, 0.15 * h * w, w, h)
        if quad is not None:
            refined = _refine(c, quad)
            if refined is not None:
                return refined / scale
    # Interpolate the background between the left and right rim to follow
    # lighting gradients across a table or the opening of a card stand.
    left = np.median(gray[:, :5], axis=1).astype(np.float32)
    right = np.median(gray[:, -5:], axis=1).astype(np.float32)
    background = cv.resize(np.stack([left, right], axis=1), (w, h), interpolation=cv.INTER_LINEAR)
    delta = cv.absdiff(gray, np.uint8(background))
    for threshold in (19, 7, 40):
        mask = cv.morphologyEx(np.uint8(delta > threshold), cv.MORPH_CLOSE, np.ones((11, 11), np.uint8))
        contours, _ = cv.findContours(mask, cv.RETR_EXTERNAL, cv.CHAIN_APPROX_NONE)
        large = [c for c in contours if cv.contourArea(c) > 0.075 * h * w]
        if len(large) == 1:
            c = large[0]
            quad = _quad(c, 0.15 * h * w, w, h)
            if quad is not None:
                refined = _refine(c, quad)
                if refined is not None:
                    return refined / scale
    # A phone stand can put the long side or bottom right up against the
    # guide. Permit that only for a proposal the visual reader will verify.
    blurred = cv.GaussianBlur(gray, (7, 7), 1.2)
    _, ink = cv.threshold(blurred, 0, 255, cv.THRESH_BINARY_INV | cv.THRESH_OTSU)
    mask = cv.morphologyEx(ink, cv.MORPH_CLOSE, np.ones((7, 7), np.uint8))
    contours, _ = cv.findContours(mask, cv.RETR_EXTERNAL, cv.CHAIN_APPROX_NONE)
    large = [c for c in contours if cv.contourArea(c) > 0.15 * h * w]
    if len(large) == 1:
        quad = _quad(large[0], 0.15 * h * w, w, h, require_margin=False)
        if quad is not None:
            refined = _refine(large[0], quad)
            if refined is not None:
                return refined / scale
    return None


def level_glare(image):
    """Estimate veiling light from the dark border instead of boosting whites."""
    h, w = image.shape[:2]
    small = cv.resize(image, (88, 124), interpolation=cv.INTER_AREA)
    black = np.partition(np.min(small, axis=2), 3, axis=1)[:, 3].astype(np.float32)
    luminance = cv.GaussianBlur(black, (1, 13), 2.8)
    if luminance.max() - luminance.min() < 29:
        return image
    veil = cv.resize(np.clip(luminance - luminance.min(), 0, 162), (1, h), interpolation=cv.INTER_LINEAR)[
        :, :, None
    ]
    return np.uint8(np.clip((image.astype(np.float32) - veil) * (255 / (255 - veil)), 0, 255))


def _windows(gray, region, levels):
    """Enlarge the original pixels and search a neighborhood at each scale."""
    cols, rows = region[4:]
    dx, dy = max(2, round(cols * 0.08)), max(2, round(rows * 0.1))
    x, y, r, b = _rect(gray, region)
    d_x = max(2, round(dx * (r - x) / cols))
    d_y = max(2, round(dy * (b - y) / rows))
    area = gray[max(y - d_y, 0) : b + d_y, max(x - d_x, 0) : r + d_x]
    for level in levels:
        dest = (round((cols + 2 * dx) * level), round((rows + 2 * dy) * level))
        yield cv.resize(area, dest, interpolation=cv.INTER_AREA)


def scores(gray, features, short):
    outputs = []
    for region, raw in zip(REGIONS[1:-1], features[1:-1]):
        # Region search compensates for small alignment errors and lens distortion.
        w, h = region[4:]
        crops = list(_windows(gray, region, (0.94, 1.0, 1.06)))
        corr = []
        for ref in raw[short]:
            tmpl = ref.reshape(h, w)
            if tmpl.std() < 5:
                corr.append(0.0)
                continue
            corr.append(max(float(cv.matchTemplate(v, tmpl, cv.TM_CCOEFF_NORMED).max()) for v in crops))
        outputs.append(corr)
    return np.array(outputs).T


# Crop the distinguishing strokes inside each stored region (left, top, right, bottom).
DETAIL_BOXES = ((2, 2, 16, 12), (2, 7, 28, 19), (1, 1, 11, 11), (2, 1, 32, 6))


def _sharpen(tile):
    enlarged = cv.resize(tile.astype(np.float32), None, fx=2, fy=2, interpolation=cv.INTER_CUBIC)
    return enlarged - cv.GaussianBlur(enlarged, (9, 9), 2.1)


def _break_ties(gray, features, short, face, local, weights, order):
    """Take a closer look at the fine print only for similar printings."""
    shortlist = order[:5]
    close = shortlist[
        (weights[shortlist] >= max(0.74, weights[order[0]] - 0.06)) & (face[shortlist] >= 0.85)
    ]
    if len(close) < 2:
        return order
    # Subtract local illumination so the symbol and collector digits still
    # count when the glare or the tint of the paper differs from the scan.
    ranking = 0.44 * face[close] + local[close] @ np.array([0.09, 0.07, 0.05, 0.02, 0.02])
    for k, (bounds, weight) in enumerate(zip(DETAIL_BOXES, (0.14, 0.10, 0.04, 0.03)), 1):
        region = REGIONS[k]
        w, h = region[4:]
        l, t, r, b = bounds
        views = [_sharpen(im) for im in _windows(gray, region, (0.945, 1.0, 1.055))]
        for pos, row in enumerate(features[k][short[close]]):
            tpl = _sharpen(row.reshape(h, w))[2 * t : 2 * b, 2 * l : 2 * r]
            if tpl.std() >= 4:
                ranking[pos] += weight * max(
                    float(cv.matchTemplate(view, tpl, cv.TM_CCOEFF_NORMED).max()) for view in views
                )
    order[np.isin(order, close)] = close[np.argsort(-ranking)]
    return order


def _unit(x):
    x = x.astype(np.float32)
    x -= x.mean(axis=1, keepdims=True)
    x /= np.maximum(np.linalg.norm(x, axis=1, keepdims=True), 1)
    return x


def register(gray, features):
    # Compare possible border crops on a small grid. Sample centers are
    # averages over each grid cell, just as in the reference images.
    widths = (np.arange(20, dtype=np.float32) - 9.5) * 8
    heights = (np.arange(28, dtype=np.float32) - 13.5) * 8
    proxy = cv.resize(gray, (192, 268), interpolation=cv.INTER_AREA)
    proxy = cv.boxFilter(proxy, cv.CV_32F, (8, 8))
    bank = _unit(features[0])
    best = np.array([0.0, 0.0, 1.0, 1.0], np.float32)
    indices = np.arange(len(bank))
    for step in (1.0, 0.35, 0.12):
        if step == 1.0:
            params = np.mgrid[-1:2, -1:2, -2:3].reshape(3, -1).T
            choices = np.column_stack((params, params[:, 2]))
        else:
            choices = np.mgrid[-1:2, -1:2, -1:2, -1:2].reshape(4, -1).T
        poses = np.float32(best + choices * np.array([4, 5, 0.05, 0.05]) * step)
        x = 96 + poses[:, 0, None] + poses[:, 2, None] * widths
        y = 134 + poses[:, 1, None] + poses[:, 3, None] * heights
        px = np.broadcast_to(x[:, None, :], (len(x), 28, 20)).reshape(-1, 20)
        py = np.broadcast_to(y[:, :, None], (len(y), 28, 20)).reshape(-1, 20)
        tests = cv.remap(proxy, px, py, cv.INTER_LINEAR, borderMode=cv.BORDER_REPLICATE)
        scores = _unit(tests.reshape(len(x), -1)) @ bank[indices].T
        best = poses[scores.argmax() // len(indices)]
        if step == 1.0 and len(indices) > 12:
            indices = np.argsort(-scores.max(0))[:12]
    peak = scores.max(0)
    dx, dy, sx, sy = best
    h, w = gray.shape
    center = np.float32([(0.5 + dx / 192) * w, (0.5 + dy / 268) * h])
    half = np.float32([sx * 80 / 192 * w, sy * 112 / 268 * h])
    x, y = np.maximum(np.rint(center - half).astype(int), 0)
    r, b = np.rint(center + half).astype(int)
    return gray[y:b, x:r], indices, peak, np.float32([x / w, y / h, r / w, b / h])


def _item(card):
    return dict(
        card_uuid=card.uuid,
        name=card.name,
        set_code=card.code,
        collector_number=card.number,
        layout=card.layout,
        is_token=card.token,
        finishes=card.finishes,
        printed_names=card.aliases,
        matches=["name"],
        conflicts=[],
        uncertain=[],
    )


def _label(card):
    if card.code == "PLST":
        return "list"
    if card.silver_stamp:
        return "planeswalkerstamped"
    return "datestamped" if card.stamp_year else "ordinary"


def _compare_promo(candidates, labels, photo, features, keys):
    """Compare a promo's actual stamp location with its ordinary counterpart."""
    label = labels[candidates[0]["card_uuid"]]
    if label not in {"ordinary", "planeswalkerstamped"}:
        return candidates

    def pair(item):
        return family(item["set_code"], item["collector_number"], labels[item["card_uuid"]])

    root = pair(candidates[0])
    options = [
        c
        for c in candidates
        if labels[c["card_uuid"]] in {"ordinary", "planeswalkerstamped"}
        and pair(c) == root
        and c["card_uuid"] in keys
    ]
    if len(options) != 2 or labels[options[1]["card_uuid"]] == label:
        return candidates
    gray = cv.cvtColor(photo, cv.COLOR_BGR2GRAY)
    region = REGIONS[-1]
    views = list(_windows(gray, region, (0.95, 1.0, 1.055)))
    sharp = [_sharpen(view) for view in views]

    def compare(item):
        mark = features[-1][keys.index(item["card_uuid"])].reshape(region[5], region[4])
        if mark.std() < 6:
            return 0.0
        fine = _sharpen(mark)
        shape = max(float(cv.matchTemplate(view, mark, cv.TM_CCOEFF_NORMED).max()) for view in views)
        edges = max(float(cv.matchTemplate(view, fine, cv.TM_CCOEFF_NORMED).max()) for view in sharp)
        return 0.45 * shape + 0.55 * edges

    if compare(options[1]) > compare(options[0]) + 0.025:
        return [options[1], *(c for c in candidates if c is not options[1])]
    return candidates


def _probe(engine, frame, points):
    from .live import full_detail

    photo = full_detail(frame, points, limit=480)
    h, w = photo.shape[:2]
    if min(h, w) < 100:
        return None
    adjusted = level_glare(photo)
    trims = (0, 0.04, 0.085, 0.13, 0.18, 0.23, 0.27)
    views = [adjusted[round(h * p) : round(h * (1 - p)), round(w * p) : round(w * (1 - p))] for p in trims]
    hits = engine.model.suggest(views + [v[::-1, ::-1] for v in views], count=12)
    # Some special printings reuse one placeholder drawing across many
    # different titles. Prefer a real title read if the art cannot separate them.
    ambiguous = (
        len(
            {
                engine.names[uid]
                for uid, score, _ in hits
                if uid in engine.names and score >= hits[0][1] - 0.05
            }
        )
        >= 4
    )
    tried = set()
    for uid, strength, orientation in hits:
        if strength < 0.65 or len(tried) >= 4:
            break
        if uid not in engine.names:
            continue
        name = engine.names[uid]
        if name in tried:
            continue
        # A dark or glossy photo can put the right artwork slightly below
        # another name. Verify alternatives against stronger face and print cues.
        alternative = ambiguous or bool(tried) or strength < 0.76
        tried.add(name)
        inverted = orientation >= len(views)
        scale = 1 - 2 * trims[orientation % len(views)]
        found = _verify(
            engine,
            frame,
            points,
            name,
            inverted,
            scale,
            alternative=alternative,
            check_title=strength < 0.88,
        )
        # On small binder crops the strongest artwork match can omit the
        # printed border. Recheck the leading names against the full frame
        # before paying for a title read or trying weaker artwork.
        if not found and len(tried) <= 2 and 0.8 <= scale < 1:
            found = _verify(engine, frame, points, name, inverted, 1.0,
                            alternative=alternative, check_title=strength < 0.88)
        if not found and len(tried) == 1 and strength >= 0.80 and scale >= 0.8:
            # The visible border of the artwork can taper below the title.
            # Check both short edges before handing a tilted view to OCR.
            for first in (2, 0):
                adjusted_points = points.copy()
                edge = adjusted_points[first : first + 2]
                edge += (edge - edge.mean(axis=0)) * 0.14
                found = _verify(
                    engine, frame, adjusted_points, name, inverted, 1.0,
                    alternative=alternative, check_title=strength < 0.88,
                )
                if found:
                    break
        if found:
            return found
    return None


def _verify(engine, frame, points, name, inverted, scale, *, alternative=False, check_title=False):
    from .live import full_detail

    group = {card.uuid: card for card in engine.printings[name]}
    examples = lookup(engine.database, engine.model, group)
    if not examples:
        return None
    center = points.mean(axis=0)
    expanded = center + (points - center) * (1.2 * scale)
    if inverted:
        expanded = np.roll(expanded, 2, axis=0)
    image = full_detail(frame, expanded, limit=1300)
    gray = cv.cvtColor(level_glare(image), cv.COLOR_BGR2GRAY)
    keys = list(examples)
    features = unpack(examples.values())
    gray, short, peaks, box = register(gray, features)
    if peaks.max() < (0.94 if alternative else 0.855):
        return None
    # Use only plausible whole-card matches for detail comparison. The
    # artwork model can identify a name even across hundreds of reprints.
    indices = np.argsort(-peaks)[:10]
    short = short[indices]
    face = peaks[indices]
    local = scores(gray, features, short)
    weights = local @ np.array([0.19, 0.24, 0.05, 0.08, 0.06]) + 0.38 * face
    order = np.argsort(-weights)
    best = order[0]
    if weights[best] < 0.76 or face[best] < 0.85 or (check_title and local[best, 4] < 0.44):
        return None
    if alternative and (weights[best] < 0.80 or face[best] < 0.94 or local[best, 4] < 0.69):
        return None
    # Modern frames print the number and set code in the lower-left.
    # Earlier frames put artist or copyright text there instead.
    frame_style = group[keys[short[best]]].frame
    if frame_style == "2015":
        order = _break_ties(gray, features, short, face, local, weights, order)
    elif frame_style == "2003" and len(order) > 1:
        # Collector-number comparisons at modern coordinates actually compare
        # the artist line here. Use the face, expansion symbol and title.
        close = order[(weights[order] >= weights[best] - .025) & (face[order] >= .90)]
        if len(close) > 1:
            ranks = .85 * face[close] + .12 * local[close, 0] + .03 * local[close, 4]
            order[np.isin(order, close)] = close[np.argsort(-ranks)]
    # A prerelease date stamp sits in the art. Its footer is the same as
    # the ordinary printing. Break close ties in this pair by the whole
    # face, then let the stamp model override when it has clear evidence.
    if order[0] != 0 and weights[0] >= weights[order[0]] - .02:
        winner, strongest = (group[keys[short[j]]] for j in (order[0], 0))
        a, b = _label(winner), _label(strongest)
        if ({a, b} == {"ordinary", "datestamped"} and
                (b == "ordinary" or face[0] - face[order[0]] > .001) and
                family(winner.code, winner.number, a) == family(strongest.code, strongest.number, b)):
            order = np.r_[0, order[order != 0]]
    ordered = [keys[short[j]] for j in order]
    ordered.extend(k for k in group if k not in ordered)
    candidates = [_item(group[key]) for key in ordered]
    labels = {key: _label(card) for key, card in group.items()}
    left, top, right, bottom = box
    unit = np.float32([[0, 0], [1, 0], [1, 1], [0, 1]])
    bounds = np.float32([[left, top], [right, top], [right, bottom], [left, bottom]])
    fitted = cv.perspectiveTransform(bounds[None], cv.getPerspectiveTransform(unit, expanded))[0]
    # Reuse the rectified pixels for stamps and learned corrections.
    ih, iw = image.shape[:2]
    upright = image[round(top * ih) : round(bottom * ih), round(left * iw) : round(right * iw)]
    layout = {"title": 0.075}
    if len(set(labels.values())) > 1:
        candidates = prioritize(candidates, labels, upright, 0.075, engine.mark_model, layout)
        if not layout.get("mark"):
            candidates = _compare_promo(candidates, labels, upright, features, keys)
    outline = np.roll(fitted, 2, axis=0) if inverted else fitted
    # Visual evidence is a best suggestion. Keep the existing strict OCR
    # status semantics and never infer a foil treatment from a reference.
    result = dict(
        status="review",
        reason="visual_review",
        evidence="printing",
        candidates=candidates[:12],
        candidate_count=len(candidates),
        rotation=180 if inverted else 0,
        layout=layout,
        finish=None,
    )
    return result, outline, upright


def printing_from_title(engine, upright, name, top):
    """Recheck only this title's printings if the art search missed the correct name."""
    if len(engine.printings.get(name, ())) < 2:
        return None
    corners = edge_outline(upright)
    if corners is not None:
        found = _verify(engine, upright, corners, name, False, 1.0)
        if found:
            return found[0]["candidates"][0]["card_uuid"]
    # The position of the title estimates the size of a card in a loose guide.
    scale = min(1.0, max(0.54, (0.5 - top) / 0.425))
    points = np.float32([[0, 0], [1, 0], [1, 1], [0, 1]]) * np.float32(upright.shape[:2][::-1])
    found = _verify(engine, upright, points, name, False, scale)
    return found[0]["candidates"][0]["card_uuid"] if found else None


def recognize(engine, frame, outline, framed):
    if not engine.model or not engine.database or min(frame.shape[:2]) < 160:
        return None
    scale = np.float32(frame.shape[:2][::-1])
    if not framed:
        edges = edge_outline(frame)
        if edges is not None:
            found = _probe(engine, frame, edges)
            if found:
                return found
    found = _probe(engine, frame, outline * scale)
    if found:
        return found

    if framed:
        # The guide can latch onto the artwork inside a sleeve. A failed
        # visual check is cheap to retry with the outer rim or full crop.
        edges = edge_outline(frame)
        if edges is None:
            edges = np.float32([[0, 0], [1, 0], [1, 1], [0, 1]]) * scale
        if np.max(np.abs(edges - outline * scale)) > 3:
            found = _probe(engine, frame, edges)
            if found:
                return found

    # A reflection can run across the camera rather than parallel to the card.
    # Re-estimate its illumination before locating edges and correcting tilt.
    from .live import _guide_points

    ratio = min(1.0, 1000 / max(frame.shape[:2]))
    sample = cv.resize(frame, None, fx=ratio, fy=ratio, interpolation=cv.INTER_AREA) if ratio < 1 else frame
    adjusted = level_glare(sample)
    if adjusted is not sample:
        points = _guide_points(adjusted)
        if points is None:
            points = edge_outline(adjusted)
        if points is not None:
            retry = _probe(engine, adjusted, points)
            if retry:
                result, outline, upright = retry
                return result, outline / ratio, upright
    return None
