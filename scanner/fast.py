"""Fast first pass for a live camera. A visual suggestion always remains editable."""

import cv2 as cv
import numpy as np

from .camera import _quad, _refine
from .details import REGIONS, _rect, lookup, unpack
from .marks import family, prioritize
from .finish import printed_promo


def texture_count(frame):
    """Count distinct points of detail, excluding long edges on an empty sleeve."""
    gray = cv.resize(cv.cvtColor(frame, cv.COLOR_BGR2GRAY), (224, 312), interpolation=cv.INTER_AREA)
    points = cv.goodFeaturesToTrack(gray, 100, 0.012, 5, blockSize=5)
    return 0 if points is None else len(points)


def _has_printed_detail(gray):
    """Exclude the plastic rim, mat and low-frequency reflections on an empty holder."""
    h, w = gray.shape[:2]
    inside = gray[h // 8:h - h // 8, w // 8:w - w // 8]
    tile = cv.resize(inside, (112, 156), interpolation=cv.INTER_AREA)
    detail = cv.absdiff(tile, cv.GaussianBlur(tile, (9, 9), 1.6))
    return cv.countNonZero(cv.compare(detail, 6, cv.CMP_GT)) >= 64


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


def _remove_veil(image, veil):
    """Apply the same illumination correction to each color channel."""
    gain = 255 / (255 - veil)
    adjusted = []
    for channel in cv.split(image):
        signal = cv.subtract(channel, veil, dtype=cv.CV_32F)
        cv.max(signal, 0, dst=signal)
        cv.multiply(signal, gain, dst=signal)
        adjusted.append(signal.astype(np.uint8))
    return cv.merge(adjusted)


def _dark_channel(image, size):
    b, g, r = cv.split(cv.resize(image, size, interpolation=cv.INTER_AREA))
    return cv.min(cv.min(b, g), r)


def level_glare(image):
    """Estimate veiling light from the dark border instead of boosting whites."""
    h, w = image.shape[:2]
    black = np.partition(_dark_channel(image, (88, 124)), 3, axis=1)[:, 3].astype(np.float32)
    luminance = cv.GaussianBlur(black, (1, 13), 2.8)
    if luminance.max() - luminance.min() < 29:
        return image
    veil = cv.resize(np.clip(luminance - luminance.min(), 0, 162), (w, h), interpolation=cv.INTER_LINEAR)
    return _remove_veil(image, veil)


def _band_glare(image, *, interior=False):
    """Estimate the veil cast by a reflected strip light at any angle."""
    size = (80, 112) if interior else (88, 124)
    low = _dark_channel(image, size)
    if int(low.max()) - int(low.min()) < 38:
        return None
    if interior:
        # Padded black corners can become the darkest samples along
        # a reflection and hide it. Estimate it again inside the rim.
        low[:3, :] = low[-3:, :] = low[:, :3] = low[:, -3:] = 255
        angles = np.linspace(-.84, .84, 15)
        index, coverage, sigma, best = 8, .49, 1.7, 23.
    else:
        angles = np.linspace(-.9, .9, 13)
        index, coverage, sigma, best = 4, .55, 1.8, 38.
    field = None
    # Shear a thumbnail to put each candidate reflection along columns.
    # Even the dark ink is bright under a reflection. A low percentile
    # ignores occasional black specks, unlike an absolute minimum.
    for transposed, src in enumerate((low, low.T)):
        h, w = src.shape
        # Columns more than a few pixels beyond the sheared center
        # cannot meet the half-height coverage test. Keep just enough
        # padding for the nine-tap blur and the tilted end columns.
        pad = 10
        for tilt in angles:
            transform = np.float32([[1, tilt, pad - tilt * h / 2], [0, 1, 0]])
            plane = cv.warpAffine(src, transform, (w + 2 * pad, h), borderValue=255)
            count = (plane < 255).sum(axis=0)
            floor = np.partition(plane, index, axis=0)[index].astype(np.float32)
            floor[count < coverage * h] = 0
            floor = cv.GaussianBlur(floor, (1, 9), sigma).ravel()
            center = floor[pad:w + pad]
            baseline = np.partition(center, w // 5)[w // 5] if interior else np.median(center)
            score = floor.max() - baseline
            if interior:
                # A real reflection tends to be smoother than printed art.
                score *= max(0., 1 - .08 * np.abs(np.diff(floor, n=2)).sum() / (2 * w - 2))
            if score > best:
                best = score
                veil = np.broadcast_to(np.clip(floor - 10, 0, 175), plane.shape)
                field = cv.warpAffine(veil, transform, (w, h), flags=cv.INTER_LINEAR | cv.WARP_INVERSE_MAP)
                if transposed:
                    field = field.T
    if field is None:
        return None
    return _remove_veil(image, cv.resize(field, image.shape[1::-1]))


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
        refs = raw[short]
        for ref, contrast in zip(refs, refs.std(axis=1)):
            tmpl = ref.reshape(h, w)
            if contrast < 5:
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


def _fine_scores(gray, raw, region, bounds):
    """Compare the strokes at twice descriptor scale, matching the camera blur."""
    w, h = region[4:]
    l, t, r, b = bounds
    blur = max(.30, 165 / gray.shape[1])

    def filtered(img):
        large = cv.resize(img.astype(np.float32), None, fx=2, fy=2, interpolation=cv.INTER_CUBIC)
        return large - cv.GaussianBlur(large, (0, 0), 3.)

    views = [filtered(im) for im in _windows(gray, region, (.94, 1., 1.06))]
    values = []
    for row in raw:
        ref = cv.GaussianBlur(row.reshape(h, w).astype(np.float32), (0, 0), blur)
        tpl = filtered(ref)[t * 2:b * 2, l * 2:r * 2]
        if tpl.std() < 2:
            return None
        values.append(max(float(cv.matchTemplate(v, tpl, cv.TM_CCOEFF_NORMED).max()) for v in views))
    return np.array(values)


def _small_print(gray, features, short, face, weights, order, cards):
    """Resolve close reprints without comparing identical promo footers."""
    if gray.shape[1] < 150 or len(order) < 2:
        return order
    best = order[0]
    close = []
    families = set()
    for j in order[:5]:
        if face[j] < max(.85, face[best] - .003) or weights[j] < weights[best] - .015:
            continue
        card = cards[j]
        key = family(card.code, card.number, _label(card))
        key = key[0], key[1].upper()
        if key not in families:
            close.append(j)
            families.add(key)
    if len(close) < 2 or close[0] != best:
        return order

    # A large, sharp crop can still show two near-identical variants
    # from one set. In that case the symbol is shared and the collector
    # digits are often the only distinguishing strokes on the face.
    same_set = len({cards[j].code for j in close}) == 1
    ids = short[close]
    if gray.shape[1] > 350:
        # Include the final digit of the collector number, but exclude
        # rarity, finish, and the artist. A common set code says nothing
        # about which of two numbers is printed.
        digits = _fine_scores(gray, features[2][ids], REGIONS[2], (9, 10, 23, 15))
        if digits is None:
            return order
        win = int(digits.argmax())
        # A lower absolute correlation needs greater separation from
        # the existing choice, especially on a soft image.
        if digits[win] < .86 or digits[win] - digits[0] < (.018 if digits[win] >= .90 else .045):
            return order
        if not same_set:
            code = _fine_scores(gray, features[2][ids], REGIONS[2], (3, 12, 16, 18))
            if code is None or code[win] < code[0] or digits[win] - digits[0] < .03:
                return order
            # The number line on older modern frames includes a slash and
            # set size. Similar digits must not defeat a clear set symbol.
            symbol = _fine_scores(gray, features[1][ids], REGIONS[1], (4, 4, 14, 11))
            if symbol is not None and symbol[0] >= .80 and symbol[0] - symbol[win] > .10:
                return order
        return np.r_[close[win], order[order != close[win]]]

    # On smaller crops, weigh both lines and the expansion symbol.
    footer = _fine_scores(gray, features[2][ids], REGIONS[2], (3, 7, 19, 18))
    code = _fine_scores(gray, features[2][ids], REGIONS[2], (3, 12, 17, 18))
    if footer is None or code is None:
        return order
    symbol = _fine_scores(gray, features[1][ids], REGIONS[1], (4, 4, 14, 11))
    if symbol is None:
        return order
    rank = code + .4 * symbol + .3 * footer
    win = int(rank.argmax())
    # A clear expansion symbol can decide between different sets even
    # when the collector strokes are indistinguishable at this resolution.
    decisive_symbol = (not same_set and symbol[win] - symbol[0] > .12 and face[close[win]] >= face[best])
    if (rank[win] - rank[0] < .025 or code[win] < code[0] - (.005 if decisive_symbol else 0)
            or footer[win] < footer[0] - .005):
        return order
    return np.r_[close[win], order[order != close[win]]]


def _unit(x):
    x = x.astype(np.float32)
    x -= x.mean(axis=1, keepdims=True)
    x /= np.maximum(np.linalg.norm(x, axis=1, keepdims=True), 1)
    return x


# The same offsets are sampled for every hypothesis, even on a retry.
_COARSE = np.mgrid[-1:2, -1:2, -2:3].reshape(3, -1).T
_POSES = np.column_stack((_COARSE, _COARSE[:, 2])) * [4, 5, .05, .05]
_REFINE = np.mgrid[-1:2, -1:2, -1:2, -1:2].reshape(4, -1).T * [4, 5, .05, .05]


def _shape_vectors(x):
    # Suppress broad lighting differences on 20 x 28 thumbnails. Keep
    # contours of the artwork, text box and frame for the alignment.
    batch = x.reshape(-1, 28, 20).astype(np.float32)
    smooth = cv.GaussianBlur(batch.transpose(1, 2, 0).copy(), (7, 7), 1.6)
    return _unit((batch - smooth.reshape(28, 20, -1).transpose(2, 0, 1)).reshape(len(x), -1))


def register(gray, features, *, shape=False):
    # Compare possible border crops on a small grid. Sample centers are
    # averages over each grid cell, just as in the reference images.
    widths = (np.arange(20, dtype=np.float32) - 9.5) * 8
    heights = (np.arange(28, dtype=np.float32) - 13.5) * 8
    proxy = cv.resize(gray, (192, 268), interpolation=cv.INTER_AREA)
    proxy = cv.boxFilter(proxy, cv.CV_32F, (8, 8))
    normalize = _shape_vectors if shape else _unit
    bank = normalize(features[0])
    best = np.array([0.0, 0.0, 1.0, 1.0], np.float32)
    indices = np.arange(len(bank))
    for step in (1.0, 0.35, 0.12):
        poses = np.float32(best + (_POSES if step == 1.0 else _REFINE * step))
        x = 96 + poses[:, 0, None] + poses[:, 2, None] * widths
        y = 134 + poses[:, 1, None] + poses[:, 3, None] * heights
        px = np.broadcast_to(x[:, None, :], (len(x), 28, 20)).reshape(-1, 20)
        py = np.broadcast_to(y[:, :, None], (len(y), 28, 20)).reshape(-1, 20)
        tests = cv.remap(proxy, px, py, cv.INTER_LINEAR, borderMode=cv.BORDER_REPLICATE)
        scores = normalize(tests.reshape(len(x), -1)) @ bank[indices].T
        best = poses[scores.argmax() // len(indices)]
        if step == 1.0 and len(indices) > 12:
            # Do not discard matching reprints before the pose is
            # refined. Most names still need at most twelve candidates.
            coarse = scores.max(0)
            limit = min(48, max(12, np.count_nonzero(coarse >= coarse.max() - .04)))
            indices = np.argsort(-coarse)[:limit]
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
    if label not in {"ordinary", "planeswalkerstamped", "datestamped"}:
        return candidates, False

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
    if len(options) != 2 or labels[options[0]["card_uuid"]] == labels[options[1]["card_uuid"]]:
        return candidates, False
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

    ordinary, stamped = options
    if labels[ordinary["card_uuid"]] != "ordinary":
        ordinary, stamped = stamped, ordinary
    plain, promo = compare(ordinary), compare(stamped)
    if label == "datestamped":
        # The ordinary and prerelease cards usually share this corner.
        # Switch only when the silver stamp is a much better match.
        if (candidates[0]["card_uuid"] not in keys or promo < .78
                or promo < max(plain, compare(candidates[0])) + .06):
            return candidates, False
        winner = stamped
    elif abs(promo - plain) > .025:
        winner = stamped if promo > plain else ordinary
    else:
        return candidates, False
    # Preserve strong, independent agreement with the actual corner of
    # this printing when the generic stamp detector is less certain.
    decisive = max(plain, promo) >= .76 and abs(promo - plain) >= .08
    if winner is not candidates[0]:
        candidates = [winner, *(c for c in candidates if c is not winner)]
    return candidates, decisive


def detail_outline(frame):
    """Find one patch of printed detail despite a reflection crossing the border."""
    from .camera import _order

    h, w = frame.shape[:2]
    scale = min(1., 580 / max(w, h))
    thumb = cv.resize(frame, None, fx=scale, fy=scale, interpolation=cv.INTER_AREA) if scale < 1 else frame
    gray = cv.cvtColor(thumb, cv.COLOR_BGR2GRAY)
    sh, sw = gray.shape
    edges = cv.morphologyEx(gray, cv.MORPH_GRADIENT, np.ones((3, 3), np.uint8))
    kernel = np.ones((19, 19), np.uint8)
    best, boundary, quality = None, None, 0.
    for threshold in (14, 24, 9):
        mask = cv.morphologyEx(np.uint8(edges > threshold), cv.MORPH_CLOSE, kernel)
        contours, _ = cv.findContours(mask, cv.RETR_EXTERNAL, cv.CHAIN_APPROX_NONE)
        large = [c for c in contours if cv.contourArea(c) > .08 * gray.size]
        if len(large) != 1:
            continue
        rect = cv.minAreaRect(large[0])
        a, b = sorted(rect[1])
        if not .61 < a / b < .81 or a * b > .89 * gray.size:
            continue
        fill = cv.contourArea(large[0]) / (a * b)
        if fill < .66:
            continue
        # A tilted card can just cross a guide edge. Allow the corner to
        # project slightly beyond it while still requiring most of the face.
        points = _order(cv.boxPoints(rect))
        if np.any(points < -sw * .05) or np.any(points > np.float32([sw, sh]) + sw * .05):
            continue
        confidence = fill - 2 * abs(a / b - .718)
        if confidence > quality:
            best, boundary, quality = points, large[0], confidence
            if quality >= .94:
                break
    if best is None:
        return None
    # A phone tilted toward the far edge makes one end narrower. When
    # all four edges are reliable, correct that perspective as well.
    quad = _quad(cv.convexHull(boundary), .14 * gray.size, sw, sh, require_margin=False)
    if quad is not None:
        fitted = _refine(boundary, quad)
        if fitted is not None and np.max(np.abs(fitted - best)) < .05 * sw:
            return fitted / scale
    return best / scale


def _printed_edges(frame):
    """Find long printed edges on mats whose texture overwhelms a silhouette."""
    from .camera import _order

    scale = min(1., 600 / max(frame.shape[:2]))
    gray = cv.cvtColor(cv.resize(frame, None, fx=scale, fy=scale, interpolation=cv.INTER_AREA),
                       cv.COLOR_BGR2GRAY)
    h, w = gray.shape
    faint = cv.Canny(gray, 22, 65)
    # A transparent holder can be a second, larger rectangle around the
    # card. Keep nested outlines and prefer an edge between the outer
    # plastic and the printed inner frame.
    closed = cv.morphologyEx(faint, cv.MORPH_CLOSE, np.ones((5, 5), np.uint8))
    contours, _ = cv.findContours(closed, cv.RETR_LIST, cv.CHAIN_APPROX_NONE)
    borders = []
    for contour in contours:
        corners = _quad(contour, .22 * gray.size, w, h, require_margin=False)
        if corners is None or cv.contourArea(corners) > .91 * gray.size:
            continue
        sides = np.linalg.norm(corners - np.roll(corners, 1, axis=0), axis=1)
        if .64 < (sides[1] + sides[3]) / (sides[0] + sides[2]) < .80:
            borders.append((contour, corners))
    if borders:
        borders.sort(key=lambda pair: cv.contourArea(pair[1]))
        contour, corners = borders[len(borders) // 2]
        fitted = _refine(contour, corners)
        yield (fitted if fitted is not None else corners) / scale

    # Remove short edges from the pattern before fitting a hull.
    edges = cv.Canny(gray, 30, 84)
    _, labels, stats, _ = cv.connectedComponentsWithStats(edges)
    keep = np.uint8(stats[:, 2:4].max(axis=1) > .055 * w)
    keep[0] = 0
    points = cv.findNonZero(keep[labels])
    if points is not None:
        quad = _quad(cv.convexHull(points), .14 * gray.size, w, h, require_margin=False)
        if quad is not None:
            fitted = _refine(points, quad)
            if fitted is not None:
                yield fitted / scale

    # Recover fainter edges if the rim was interrupted by a reflection.
    contours, _ = cv.findContours(faint, cv.RETR_LIST, cv.CHAIN_APPROX_SIMPLE)
    long_edges = [c for c in contours if max(cv.boundingRect(c)[2:]) > w * .055]
    if long_edges:
        rect = cv.minAreaRect(np.concatenate(long_edges))
        a, b = sorted(rect[1])
        if .14 * gray.size < a * b < .89 * gray.size and .58 < a / b < .85:
            yield _order(cv.boxPoints(rect)) / scale


def _probe(engine, frame, points, *, fitted=False, recovery=False):
    from .live import full_detail

    photo = full_detail(frame, points, limit=480)
    h, w = photo.shape[:2]
    if min(h, w) < 100:
        return None
    adjusted = level_glare(photo)
    # When the guide has a good perimeter, search both orientations with
    # the border intact. The wide range of crops is for loose framing.
    trims = (0, .04) if fitted else (0, 0.04, 0.085, 0.115, 0.13, 0.18, 0.23, 0.27)
    views = [adjusted[round(h * p) : round(h * (1 - p)), round(w * p) : round(w * (1 - p))] for p in trims]
    if recovery and adjusted is not photo:
        # A second correction can erase low-contrast art on a dark card.
        # Compare the already corrected crop as well, in the same pass.
        views.append(photo)
        trims = (*trims, 0.)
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
    if ambiguous and len({
        engine.names[uid] for uid, score, _ in hits
        if uid in engine.names and score >= hits[0][1] - .015
    }) >= 4:
        # With near-identical artwork across unrelated names, the right
        # title may not even be in the shortlist. Let the title reader decide.
        return None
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
        # Similar frames and playtest artwork can give two different
        # titles a modest art score. In that case require the same strong
        # print and title evidence for both, even for the first result.
        # On a small crop the frame itself can dominate the match.
        # Verify modest artwork scores even if there is no close rival.
        contested = strength < .8 and (w < 300 or any(
            score >= strength - .07 and engine.names.get(key) not in (None, name)
            for key, score, _ in hits
        ))
        alternative = ambiguous or bool(tried) or strength < 0.76 or contested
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
            recovery=recovery,
        )
        # On small binder crops the strongest artwork match can omit the
        # printed border. Recheck the leading names against the full frame
        # before paying for a title read or trying weaker artwork.
        if not found and len(tried) <= 2 and .72 <= scale < 1:
            # A close crop can maximize artwork similarity by cutting off
            # part of the printed frame. Recover that margin once.
            wider = 1.0 if scale >= .80 else .83
            found = _verify(engine, frame, points, name, inverted, wider,
                            alternative=alternative, check_title=strength < .88, recovery=recovery)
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


def _finish_peers(candidates, group, keys, short, order, face, weights, gray, features):
    """Keep near-identical faces for the finish check on the original pixels."""
    first = candidates[0]
    lead = order[0]
    if len(first["finishes"]) != 1 or first["card_uuid"] != keys[short[lead]]:
        return
    primary = group[first["card_uuid"]]
    code, number = family(primary.code, primary.number, _label(primary))
    indexed = {keys[short[j]]: j for j in order}
    for item in candidates[1:12]:
        j = indexed.get(item["card_uuid"])
        if j is None:
            continue
        if abs(face[j] - face[lead]) > .003 or abs(weights[j] - weights[lead]) > .01:
            continue
        other = group[keys[short[j]]]
        if (other.code == code and other.number.rstrip("★") == number.rstrip("★")
                and other.finishes and other.finishes != primary.finishes
                and _label(other) == "ordinary"):
            item["matches"].append("same_printed_number")
        elif (other.code == code and "foil" in primary.finishes and "nonfoil" in other.finishes
              and _label(primary) == _label(other) == "ordinary"
              and abs(face[j] - face[lead]) < .0015 and abs(weights[j] - weights[lead]) < .004):
            # A special foil can share the entire face with a different
            # collector number. Require the digits to independently favor
            # the regular edition. Only a physical dot can break this tie.
            ids = short[[lead, j]]
            digits = _fine_scores(gray, features[2][ids], REGIONS[2], (9, 10, 23, 15))
            if digits is not None and digits[1] >= .90 and digits[1] - digits[0] >= .01:
                item["matches"].append("nonfoil_peer")


def _verify(engine, frame, points, name, inverted, scale, *, alternative=False, check_title=False, recovery=False):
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
    # For a final retry under glare, insist on matching independent
    # printed details in addition to a strong contrast-normalized face.
    shape = recovery and len(keys) <= 128
    gray, short, peaks, box = register(gray, features, shape=shape)
    required = .88 if shape else (.87 if alternative else .855)
    if peaks.max() < required or not _has_printed_detail(gray):
        return None
    # Use only plausible whole-card matches for detail comparison. The
    # artwork model can identify a name even across hundreds of reprints.
    # A shared illustration can leave more than ten essentially tied
    # faces. Give those collector numbers a chance to disambiguate.
    limit = min(28, max(10, np.count_nonzero(peaks >= peaks.max() - .006)))
    indices = np.argsort(-peaks)[:limit]
    short = short[indices]
    face = peaks[indices]
    local = scores(gray, features, short)
    weights = local @ np.array([0.19, 0.24, 0.05, 0.08, 0.06]) + 0.38 * face
    order = np.argsort(-weights)
    best = order[0]
    if weights[best] < 0.76 or face[best] < 0.85 or (check_title and local[best, 4] < 0.44):
        return None
    if shape:
        title_min = .85 if alternative and face[best] < .90 else .69
        if weights[best] < .85 or face[best] < .88 or local[best, 4] < title_min:
            return None
    if alternative and not shape:
        # Small crops can blur the title even when the full card and
        # other independent regions agree very closely.
        title_min = .60 if gray.shape[1] < 350 and face[best] >= .95 and weights[best] >= .915 else .69
        # Haze can reduce whole-face contrast without hiding the text
        # or expansion symbol. In that case require all three independent
        # regions to match more tightly before accepting a suggested card.
        details_agree = (face[best] >= .87 and weights[best] >= .82
                         and local[best, 0] >= .86 and local[best, 1] >= .75
                         and local[best, 4] >= .89)
        if not details_agree and (weights[best] < .80 or face[best] < .94 or local[best, 4] < title_min):
            return None
    # A sleeve rim can fit the artwork but leave fine print displaced
    # by several letters. Recheck the same title on a different rim only
    # for weak, closely competing printings. The stricter verification
    # below uses the original pixels and never retries recursively.
    if (not alternative and len(order) > 1 and min(frame.shape[:2]) >= 350
            and face[best] < .93 and weights[best] < .87
            and weights[order[1]] > weights[best] - .025):
        for other in _printed_edges(frame):
            if np.max(np.abs(other - points)) < 4:
                continue
            stronger = _verify(engine, frame, other, name, inverted, 1., alternative=True)
            if stronger:
                return stronger
    # Modern frames print the number and set code in the lower-left.
    # Earlier frames put artist or copyright text there instead.
    frame_style = group[keys[short[best]]].frame
    if frame_style == "2015":
        order = _break_ties(gray, features, short, face, local, weights, order)
        order = _small_print(gray, features, short, face, weights, order, [group[keys[j]] for j in short])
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
        # The stamp classifier sees both corners of the artwork. Let it
        # settle a near-tie after comparing the printed stamp patches.
        candidates, strong_corner = _compare_promo(candidates, labels, upright, features, keys)
        lead = order[0]
        close = {keys[short[j]] for j in order
                 if face[j] >= max(.93, face[lead] - .01) and weights[j] >= weights[lead] - .025}
        candidates = prioritize(candidates, labels, upright, 0.075, engine.mark_model, layout,
                                close=close if len(close) > 1 else (), strong_corner=strong_corner)
    # A printed P can separate otherwise indistinguishable modern faces.
    # Never override a stamp, a different illustration or clear printed
    # digits. Multiple promos sharing PRM 0001 keep their visual order.
    if frame_style == "2015" and not layout.get("mark"):
        lead = order[0]
        promos = [keys[short[j]] for j in order
                  if face[j] >= face[lead] - .002 and weights[j] >= weights[lead] - .008
                  and group[keys[short[j]]].promo]
        if promos and printed_promo(gray):
            layout["promo_indicator"] = True
            if candidates[0]["card_uuid"] == keys[short[lead]]:
                candidates.sort(key=lambda c: c["card_uuid"] != promos[0])
                candidates[0]["matches"].append("promo_indicator")
    if not layout.get("mark") and not layout.get("promo_indicator"):
        _finish_peers(candidates, group, keys, short, order, face, weights, gray, features)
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
    if not found and min(upright.shape[:2]) < 350:
        corrected = _band_glare(upright)
        if corrected is not None:
            found = _verify(engine, corrected, points, name, False, scale, check_title=True)
    return found[0]["candidates"][0]["card_uuid"] if found else None


def _native_retry(frame, retry, ratio):
    # Use the reflected-light correction only for recognition. Foil marks
    # and learned corrections need the original pixels in reading order.
    from .live import full_detail

    result, fitted, _ = retry
    fitted = fitted / ratio
    corners = np.roll(fitted, 2, axis=0) if result["rotation"] == 180 else fitted
    return result, fitted, full_detail(frame, corners, limit=1800)


def _reflection_views(frame, ratio):
    sample = (cv.resize(frame, None, fx=ratio, fy=ratio, interpolation=cv.INTER_AREA)
              if ratio < 1 else frame)
    return sample, _band_glare(sample)


def _open_end(frame):
    """Find the top and long sides against a plain stand when the bottom is missing."""
    h, w = frame.shape[:2]
    gray = cv.cvtColor(cv.resize(frame, (300, 418), interpolation=cv.INTER_AREA), cv.COLOR_BGR2GRAY)
    edges = cv.morphologyEx(gray, cv.MORPH_GRADIENT, np.ones((3, 3), np.uint8)) > 25
    # Avoid following the edge of the holder or an isolated reflection.
    def line(x, y, tolerance):
        slope, delta, u, v = cv.fitLine(np.float32(np.column_stack((x, y))),
                                        cv.DIST_L1, 0, .01, .01).ravel()
        if abs(slope) < .97:
            return None
        m = delta / slope
        b = v - m * u
        return (m, b) if np.mean(np.abs(y - m * x - b) <= tolerance) > .52 else None

    for turn in (0, 180):
        mask = edges if not turn else edges[::-1, ::-1]
        # The short edge is visible in the upper third of the guide.
        x = np.arange(48, 252)
        y = mask[3:155, 48:252].argmax(axis=0) + 3
        top = line(x, y, 5)
        if top is None:
            continue
        angle, offset = top
        start = int(offset + 150 * angle)
        if not 14 <= start <= 130:
            continue
        ys = np.arange(start + 32, min(start + 270, 400))
        band = mask[ys]
        # Fit the outside envelope, since a low-contrast stretch of the
        # border can leave only lines of text on some scanlines.
        def boundary(edge):
            xs = edge.argmax(axis=1)
            valid = edge.any(axis=1)
            if np.count_nonzero(valid) < .45 * len(xs):
                return None
            if np.percentile(xs[valid], 12) < 4:
                return 0., 0.
            outer = cv.erode(np.uint16(np.where(valid, xs, 300)), np.ones((11, 1), np.uint8)).ravel()
            return line(ys, outer, 5)
        left = boundary(band)
        right = boundary(band[:, ::-1])
        if right is not None:
            right = -right[0], 299 - right[1]
        if left is None or right is None:
            continue
        def side(m, b):
            a = (b + m * offset) / (1 - m * angle)
            return (a, a * angle + offset), (m * 417 + b, 417)
        tl, bl = side(*left)
        tr, br = side(*right)
        if not .62 < (tr[0] - tl[0]) / (418 - start) < 1.06:
            continue
        points = np.float32([tl, tr, br, bl]) * np.float32([w / 300, h / 418])
        if turn:
            points = np.roll(np.float32([w, h]) - points, 2, axis=0)
        yield points


def _edge_views(frame, outlines):
    """Rectify the visible part of an off-center card, even with a clipped end."""
    from .live import full_detail
    h, w = frame.shape[:2]
    seen = []
    for points in (*_open_end(frame), *outlines):
        if points is None:
            continue
        for turn in (0, 180):
            q = np.roll(points, 2, axis=0) if turn else points
            y = h - q[:, 1] if turn else q[:, 1]
            # Only extend a short edge actually touching the camera boundary.
            if max(y[2:]) < .975 * h or min(y[:2]) < .025 * h:
                continue
            wide = np.linalg.norm(q[1] - q[0])
            tall = np.mean(np.linalg.norm(q[[3, 2]] - q[:2], axis=1))
            if wide < .45 * w or not .92 * wide < tall < 1.53 * wide:
                continue
            if any(np.max(np.abs(q - earlier)) < .024 * w for earlier in seen):
                continue
            seen.append(q)
            # Perspective can make the far edge narrower. Try a short
            # series of card heights without resampling the camera twice.
            if min(q[:2, 0]) < .025 * w or max(q[:2, 0]) > .975 * w:
                # A long edge can disappear outside the image as well.
                # Keep the opposite side anchored and allow for taper.
                q = q.copy()
                side = 0 if min(q[:2, 0]) < .025 * w else 1
                q[side, 0] += (-1 if side == 0 else 1) * .05 * w
                q[3 - side, 0] += (-1 if side == 0 else 1) * .10 * w
                wide = np.linalg.norm(q[1] - q[0])
            extension = min(1.28, max(1., wide * 1.393 / tall))
            for scale in sorted({1., round(float(extension), 2), round(float(extension + .055), 2)}):
                rect = q.copy()
                rect[[3, 2]] = q[:2] + (q[[3, 2]] - q[:2]) * scale
                yield rect, turn, full_detail(frame, rect, limit=420)
            if len(seen) >= 3:
                return


def _partial_match(engine, frame, outlines):
    """An incomplete footer must not turn an artwork match into a name-only guess."""
    views = list(_edge_views(frame, outlines))
    if not views:
        return None
    hits = engine.model.suggest([v[2] for v in views], count=12)
    if not hits:
        return None
    uid, strength, _ = hits[0]
    name = engine.names.get(uid)
    if not name or strength < .78 or any(
            score > strength - .06 and engine.names.get(key) != name for key, score, _ in hits):
        return None
    cards = engine.printings[name]
    group = {card.uuid: card for card in cards}
    examples = lookup(engine.database, engine.model, group)
    if uid not in examples:
        return None
    keys = list(examples)
    features = unpack(examples.values())
    # Compare only the visible face above the rules text. The bottom
    # may lie outside the sensor, and a finger can cover the lower corner.
    def visible(tile):
        return _unit(tile.reshape(-1, 28, 20)[:, 1:15, 1:18].reshape(len(tile), -1))
    bank = visible(features[0])
    tests = np.stack([cv.resize(cv.cvtColor(v[2], cv.COLOR_BGR2GRAY), (20, 28),
                               interpolation=cv.INTER_AREA) for v in views])
    similarity = visible(tests) @ bank.T
    best = keys.index(uid)
    agreement = similarity.max(axis=0)
    order = np.argsort(-agreement)
    support = float(agreement[best])
    rival = max((float(agreement[j]) for j in order if j != best), default=0.)
    if support < .75 or support - rival < .075:
        return None
    if support < .82 and (strength < .90 or support - rival < .20):
        return None
    rect, turn, _ = views[int(similarity[:, best].argmax())]
    from .live import full_detail
    upright = full_detail(frame, rect, limit=1800)
    ordered = [group[keys[j]] for j in order]
    ordered.extend(c for c in cards if c.uuid not in examples)
    candidates = [_item(c) for c in ordered[:12]]
    candidates[0]["matches"].append("artwork")
    result = dict(status="review", reason="visual_review", evidence="printing",
                  candidates=candidates, candidate_count=len(cards), rotation=turn,
                  layout={"title": .075}, finish=None)
    return result, np.roll(rect, 2, axis=0) if turn else rect, upright


def recognize(engine, frame, outline, framed):
    if not engine.model or not engine.database or min(frame.shape[:2]) < 128:
        return None
    scale = np.float32(frame.shape[:2][::-1])
    small = min(frame.shape[:2]) < 350
    ratio = min(1.0, 1000 / max(frame.shape[:2]))
    sample = None
    corrected = None
    detail = None
    if framed:
        found = _probe(engine, frame, outline * scale, fitted=True)
        if found:
            return found
    else:
        # A glossy sleeve can hide the card boundary or connect the card
        # to the edge of the camera view. Locate the print before resorting
        # to a broad search over possible crops.
        detail = None if small else detail_outline(frame)
        if detail is not None or small:
            sample, corrected = _reflection_views(frame, ratio)
            if corrected is not None:
                points = detail if detail is not None else outline * scale
                retry = _probe(engine, corrected, points * ratio, fitted=True)
                if retry:
                    return _native_retry(frame, retry, ratio)
            if detail is not None:
                found = _probe(engine, frame, detail, fitted=True)
                if found:
                    return found
    outlines = [detail]
    if not small:
        for index, proposal in enumerate(_printed_edges(frame)):
            outlines.append(proposal)
            found = _probe(engine, frame, proposal, fitted=True)
            if found:
                return found
            if index == 0 and corrected is None:
                # The outer rim can include a wide strip of textured mat.
                # Recheck once just inside it, preserving perspective.
                center = proposal.mean(axis=0)
                inset = center + .91 * (proposal - center)
                found = _probe(engine, frame, inset, fitted=True)
                if found:
                    return found
            # Check the strongest alternative outline under glare as well.
            # Bound this retry to one pose on busy backgrounds.
            if index == 0:
                if sample is None:
                    sample, corrected = _reflection_views(frame, ratio)
                if corrected is not None:
                    retry = _probe(engine, corrected, proposal * ratio, fitted=True)
                    if retry:
                        return _native_retry(frame, retry, ratio)
    if not framed:
        edges = edge_outline(frame)
        outlines.append(edges)
        if edges is not None:
            found = _probe(engine, frame, edges)
            if found:
                return found
    found = _probe(engine, frame, outline * scale)
    if found:
        return found

    if small and not framed:
        interior = _band_glare(frame, interior=True)
        if interior is not None:
            retry = _probe(engine, interior, outline * scale, fitted=True)
            if retry:
                return _native_retry(frame, retry, 1.)

    if framed:
        # The guide can latch onto the artwork inside a sleeve. A failed
        # visual check is cheap to retry with the outer rim or full crop.
        edges = edge_outline(frame)
        outlines.append(edges)
        if edges is None:
            edges = np.float32([[0, 0], [1, 0], [1, 1], [0, 1]]) * scale
        if np.max(np.abs(edges - outline * scale)) > 3:
            found = _probe(engine, frame, edges)
            if found:
                return found

    if not small:
        partial = _partial_match(engine, frame, outlines)
        if partial:
            return partial
    if sample is None:
        sample, corrected = _reflection_views(frame, ratio)
    return _retry_under_glare(engine, frame, sample, corrected, ratio, outline * scale, framed, detail)


def _holder_outline(frame):
    """Recover a perspective outline from the parallel rims of a clear sleeve."""
    scale = min(1., 540 / max(frame.shape[:2]))
    thumb = cv.resize(frame, None, fx=scale, fy=scale, interpolation=cv.INTER_AREA)
    gray = cv.cvtColor(thumb, cv.COLOR_BGR2GRAY)
    h, w = gray.shape
    segments = cv.createLineSegmentDetector(cv.LSD_REFINE_NONE).detect(gray)[0]
    if segments is None:
        return None
    # Compare each line's position where it crosses the center of the
    # image, so even interrupted edges and cropped corners can agree.
    sides = [[], [], [], []]
    for x, y, r, b in segments.reshape(-1, 4):
        dx, dy = r - x, b - y
        if abs(dx) > .25 * w and abs(dy) < .40 * abs(dx):
            slope = dy / dx
            offset = y - slope * x
            mid = offset + slope * w / 2
            if abs(mid - h / 2) > .17 * h:
                sides[0 if mid < h / 2 else 2].append((mid, slope, -1., offset))
        elif abs(dy) > .23 * h and abs(dx) < .40 * abs(dy):
            slope = dx / dy
            offset = x - slope * y
            mid = offset + slope * h / 2
            if abs(mid - w / 2) > .17 * w:
                sides[3 if mid < w / 2 else 1].append((mid, -1., slope, offset))
    if min(map(len, sides)) < 2:
        return None
    lines = []
    for side in sides:
        values = np.float32(side)
        group = values[np.abs(values[:, 0] - np.median(values[:, 0])) < .07 * h, 1:]
        if len(group) < 2:
            return None
        lines.append(np.median(group, axis=0))
    points = np.cross(np.roll(lines, 1, axis=0), lines)
    if np.min(np.abs(points[:, 2])) < .5:
        return None
    quad = np.float32(points[:, :2] / points[:, 2:])
    lengths = np.linalg.norm(quad - np.roll(quad, 1, axis=0), axis=1)
    if not .59 < (lengths[1]+lengths[3]) / (lengths[0]+lengths[2]) < .85:
        return None
    center = quad.mean(axis=0)
    return (center + .93 * (quad - center)) / scale


def _local_glare(image):
    """Estimate broad, uneven reflections from nearby dark ink."""
    low = _dark_channel(image, (64, 90))
    floor = cv.erode(low, np.ones((3, 3), np.uint8))
    veil = cv.GaussianBlur(floor, (7, 7), 1.5)
    return _remove_veil(image, cv.resize(np.minimum(veil, 180).astype(np.float32),
                                         image.shape[1::-1]))


def _retry_under_glare(engine, frame, sample, corrected, ratio, guide, framed, detail):
    """Recover the perimeter under a broad reflection or a stripe of glare."""
    from .live import _guide_points

    small = min(sample.shape[:2]) < 350
    if small:
        # Glare across a tiny crop can bend or taper. Try a local field
        # when no straight reflection produced a verified printing.
        points = np.float32([[0, 0], [1, 0], [1, 1], [0, 1]]) * np.float32(sample.shape[1::-1])
        retry = _probe(engine, _local_glare(sample), points, fitted=True, recovery=True)
        if retry:
            return _native_retry(frame, retry, ratio)
    else:
        points = _holder_outline(sample)
        if points is not None:
            retry = _probe(engine, frame, points / ratio, fitted=True, recovery=True)
            if retry:
                return retry
            retry = _probe(engine, _local_glare(sample), points, fitted=True, recovery=True)
            if retry:
                return _native_retry(frame, retry, ratio)

    adjusted = level_glare(sample)
    if adjusted is not sample:
        points = _guide_points(adjusted)
        if points is None:
            points = edge_outline(adjusted)
        if points is not None:
            retry = _probe(engine, adjusted, points)
            if retry:
                return _native_retry(frame, retry, ratio)

    # A sleeve can reflect a lamp diagonally across both artwork and
    # collector number. Retry the same artwork and printing checks on
    # the corrected crop and any separate card outline in the guide.
    if corrected is not None:
        full = np.float32([[0, 0], [1, 0], [1, 1], [0, 1]]) * np.float32(frame.shape[1::-1])
        proposals = [full]
        located = _guide_points(corrected)
        if located is not None:
            proposals.insert(0, located / ratio)
        elif detail is not None:
            proposals.insert(0, detail)
        if framed and np.max(np.abs(full - guide)) > 3:
            proposals.append(guide)
        for proposal in proposals:
            retry = _probe(engine, corrected, proposal * ratio)
            if retry:
                return _native_retry(frame, retry, ratio)
    return None
