"""Locate separate cards anywhere in a camera frame. No page template or calibration."""
from itertools import product

import cv2 as cv
import numpy as np

from .camera import _order, _refine
from .fast import texture_count
from .live import full_detail


def _outline(contour, area, quads=()):
    perimeter = cv.arcLength(contour, True)
    polygon = cv.approxPolyDP(contour, perimeter * .022, True)
    if len(polygon) != 4:
        # A reflective sleeve can leave notches along an otherwise straight edge.
        hull = cv.convexHull(contour)
        polygon = cv.approxPolyDP(hull, cv.arcLength(hull, True) * .025, True)
    if len(polygon) != 4 or not cv.isContourConvex(polygon):
        return
    points = _order(polygon)
    edges = np.roll(points, -1, axis=0) - points
    sizes = np.linalg.norm(edges, axis=1)
    if sizes.min() < 54 or np.min(sizes / np.roll(sizes, 2)) < .64:
        return
    ratio = (sizes[0] + sizes[2]) / (sizes[1] + sizes[3])
    if not .565 <= ratio <= .86:
        return
    directions = edges / sizes[:, None]
    if np.abs((directions * np.roll(directions, 1, axis=0)).sum(axis=1)).max() > .4:
        return
    # Reject duplicate contours before fitting four robust lines. A sleeve
    # can supply several almost identical outlines across the masks.
    if any(abs(area / cv.contourArea(q) - 1) < .08 and _overlap(points, q) > .93 for q in quads):
        return
    refined = _refine(contour[::max(1, len(contour) // 360)], points)
    if refined is None:
        refined = points
    if not cv.isContourConvex(refined) or area < cv.contourArea(refined) * .84:
        return
    return refined


def _candidates(gray):
    """Bright sleeve rims, dark card edges and interrupted borders give complementary outlines."""
    blurred = cv.GaussianBlur(gray, (5, 5), .9)
    edge = cv.Canny(blurred, 14, 45)
    yield edge
    yield cv.morphologyEx(edge, cv.MORPH_CLOSE, np.ones((5, 5), np.uint8))
    for t in (18, 40, 74):
        mask = cv.threshold(blurred, t, 255, cv.THRESH_BINARY)[1]
        yield cv.morphologyEx(mask, cv.MORPH_CLOSE, np.ones((5, 5), np.uint8))
    # The outline of the artwork is often the strongest signal on dark pages.
    detail = cv.Canny(blurred, 36, 100)
    yield cv.dilate(detail, np.ones((7, 7), np.uint8))
    yield cv.dilate(cv.Canny(blurred, 22, 66), np.ones((7, 7), np.uint8))


def _faint_rims(gray):
    # Recover faint sleeve rims against dark pages without joining adjacent cards.
    soft = cv.GaussianBlur(gray, (5, 5), 1.1)
    return cv.morphologyEx(cv.Canny(soft, 8, 26), cv.MORPH_CLOSE, np.ones((3, 3), np.uint8))


def _overlap(a, b):
    return cv.intersectConvexConvex(a, b)[0] / max(1, min(cv.contourArea(a), cv.contourArea(b)))


def _order_rows(cards):
    # Reading order affects only the labels. It never determines where we crop.
    remaining = sorted(cards, key=lambda card: card[:, 1].mean())
    while remaining:
        line = remaining[0]
        limit = line[:, 1].mean() + np.ptp(line[:, 1]) * .40
        row = [card for card in remaining if card[:, 1].mean() <= limit]
        yield from sorted(row, key=lambda card: card[:, 0].mean())
        remaining = remaining[len(row):]


def _has_peers(points, quads):
    area = cv.contourArea(points)
    axis = points[1] - points[0]
    peers = []
    for q in quads:
        if not .75 * area < cv.contourArea(q) < 1.33 * area or _overlap(points, q) > .08:
            continue
        side = q[1] - q[0]
        if abs(axis @ side) < .92 * np.linalg.norm(axis) * np.linalg.norm(side):
            continue
        if any(_overlap(q, other) < .08 for other in peers):
            return True
        peers.append(q)
    return False


def _contains_cards(points, quads):
    # Ignore a large rectangular sheet enclosing two separate cards.
    area = cv.contourArea(points)
    # The enclosing outline can also be sideways across two cards. Both
    # neighbours must be distinct and substantially inside the proposal.
    inner = [q for q in quads if .07 * area < cv.contourArea(q) < .95 * area
             and _overlap(points, q) > .42]
    if any(_overlap(a, b) < .08 for i, a in enumerate(inner) for b in inner[i + 1:]):
        # The artwork and text box of one card can resemble two sideways
        # cards. Prefer the outer outline if it matches neighbouring pockets.
        if not _has_peers(points, quads):
            return True
    # A binder page or spread can itself have the proportions of one card.
    # Look for at least three separate, similarly sized smaller cards inside
    # it. Repeated outlines of one sleeve must only vote once.
    small = [q for q in quads if .012 * area < cv.contourArea(q) <= .12 * area
             and _overlap(points, q) > .90]
    distinct = []
    for q in sorted(small, key=cv.contourArea, reverse=True):
        if all(_overlap(q, other) < .1 for other in distinct):
            distinct.append(q)
            if len(distinct) >= 3 and cv.contourArea(q) >= .42 * cv.contourArea(distinct[-3]):
                return True
    return False


def _has_detail(center, points, quads):
    # Sleeve glare can have high overall contrast and enough sensor noise
    # to look textured. Require sharp details in several parts of the card.
    small = cv.resize(center, (160, 224), interpolation=cv.INTER_AREA)
    gray = cv.cvtColor(small, cv.COLOR_BGR2GRAY)
    if gray.std() < 13:
        return False
    detail = cv.absdiff(gray, cv.GaussianBlur(gray, (9, 9), 1.7))
    cells = (detail > 13).reshape(7, 32, 5, 32).sum(axis=(1, 3))
    if np.count_nonzero(cells > 10) < 6 or texture_count(center) < 55:
        return False
    # A reflection can form an outline spanning a card and an empty
    # adjacent pocket. Prefer the inner card if one end is entirely blank.
    if (cells[:2] <= 10).all() or (cells[-2:] <= 10).all():
        area = cv.contourArea(points)
        if any(.28 * area < cv.contourArea(q) < .64 * area and _overlap(points, q) > .90 for q in quads):
            return False
    return True


def _sleeved_card(gray):
    """A close sleeve can interrupt all four contours. Fit long segments instead."""
    h, w = gray.shape
    if min(h, w) < 260 or not .52 < w / h < 1.12:
        return
    scale = min(1., 800 / h)
    sample = cv.resize(gray, None, fx=scale, fy=scale, interpolation=cv.INTER_AREA)
    lines = cv.createLineSegmentDetector(cv.LSD_REFINE_STD, .55).detect(sample)[0]
    if lines is None:
        return
    segments = lines.reshape(-1, 2, 2) / scale
    lengths = np.linalg.norm(segments[:, 1] - segments[:, 0], axis=1)
    # Only long, distinct horizontal and vertical edges near the perimeter.
    sides = [[], [], [], []]
    for i in np.argsort(-lengths):
        if lengths[i] < .19 * w:
            break
        a, b = segments[i]
        dx, dy = np.abs(b - a)
        x, y = (a + b) / (2 * np.float32([w, h]))
        if dx < .15 * dy and dy > .17 * h and abs(x - .5) > .25:
            side = 0 if x < .5 else 2
        elif dy < .15 * dx and abs(y - .5) > .28:
            side = 1 if y < .5 else 3
        else:
            continue
        if len(sides[side]) < 4:
            sides[side].append((a, b))
    if not all(sides):
        return

    def intersect(left, right):
        a, b = left
        c, d = right
        u, v = b - a, d - c
        normal = np.float32([v[1], -v[0]])
        return a + u * (((c - a) @ normal) / (u @ normal))

    best, score = None, 0.
    for edges in product(*sides):
        quad = np.float32([intersect(edges[i], edges[(i + 1) % 4]) for i in range(4)])
        if np.any(quad < 2) or np.any(quad > (w - 3, h - 3)) or not cv.isContourConvex(quad):
            continue
        sizes = np.linalg.norm(np.roll(quad, -1, axis=0) - quad, axis=1)
        ratio = (sizes[0] + sizes[2]) / (sizes[1] + sizes[3])
        if not .65 < ratio < .78 or cv.contourArea(quad) < .50 * h * w:
            continue
        quality = sum(np.linalg.norm(b - a) for a, b in edges) / (w + h) - 5 * abs(ratio - .718)
        if quality > score:
            best, score = quad, quality
    return best


def _trim_protrusion(points, quads):
    """Avoid stretching one edge into glare shared with an adjacent pocket."""
    area = cv.contourArea(points)
    sizes = None
    for inner in quads:
        if not .80 * area < cv.contourArea(inner) < .95 * area or _overlap(points, inner) < .96:
            continue
        if sizes is None:
            edges = np.roll(points, -1, axis=0) - points
            sizes = np.linalg.norm(edges, axis=1)
            normals = edges[:, ::-1] * np.float32([-1, 1]) / sizes[:, None]
        delta = inner - points
        mid = (delta + np.roll(delta, -1, axis=0)) * .5
        shift = np.sum(mid * normals, axis=1) / np.roll(sizes, 1)
        # Three matching sides and one displaced outward distinguish a
        # connected reflection from a uniformly inset art or text frame.
        if .065 < max(shift) < .15 and np.count_nonzero(np.abs(shift) < .04) == 3:
            return inner
    return points


def locate(frame):
    h, w = frame.shape[:2]
    scale = min(1., 1500 / max(w, h))
    thumb = cv.resize(frame, None, fx=scale, fy=scale, interpolation=cv.INTER_AREA) if scale < 1 else frame
    gray = cv.cvtColor(thumb, cv.COLOR_BGR2GRAY)
    sh, sw = gray.shape
    area_min = max(4800, sw * sh * .008)
    quads = []

    def collect(mask, *, faint=False):
        contours, _ = cv.findContours(mask, cv.RETR_LIST, cv.CHAIN_APPROX_NONE)
        for contour in contours:
            area = cv.contourArea(contour)
            if area < area_min or area > sw * sh * .96:
                continue
            points = _outline(contour, area, quads)
            if points is None:
                continue
            # Wait for the next card to enter the frame. The edge of the
            # camera image can look like the missing side of a rectangle.
            clipped = (points < 1.6) | (points > (sw - 2.6, sh - 2.6))
            if np.any(clipped & np.roll(clipped, 1, axis=0)):
                continue
            # A clipped corner can still produce a fitted four-sided
            # outline. Check for a run of contour pixels on the frame.
            if clipped.any():
                edge = (contour <= 0) | (contour >= (sw - 1, sh - 1))
                if np.count_nonzero(edge) > .12 * np.sqrt(area):
                    continue
            if faint:
                margin = .05 * np.sqrt(area)
                near = (points < margin) | (points > (sw - margin, sh - margin))
                if np.any(near & np.roll(near, 1, axis=0)):
                    continue
                # A faint rim should only fill a gap, never replace a
                # stronger outline or introduce a second copy of a card.
                if any(.62 < area / cv.contourArea(q) < 1.62 and _overlap(points, q) > .65 for q in quads):
                    continue
            quads.append(points)

    for mask in _candidates(gray):
        collect(mask)
    collect(_faint_rims(gray), faint=True)
    if len(quads) >= 2:
        # Reflections can cut a sleeve border into several disconnected
        # segments. Use local contrast to fill gaps on multi-card pages.
        adaptive = cv.adaptiveThreshold(cv.GaussianBlur(gray, (5, 5), .9), 255,
                                        cv.ADAPTIVE_THRESH_GAUSSIAN_C, cv.THRESH_BINARY, 41, 1)
        collect(adaptive, faint=True)
    chosen = []
    for points in sorted(quads, key=cv.contourArea, reverse=True):
        if any(_overlap(points, q) > .42 for q in chosen) or _contains_cards(points, quads):
            continue
        # Do not identify empty sleeves or a solid, card-shaped object.
        crop = full_detail(thumb, points, limit=340)
        center = crop[20:-20, 14:-14]
        if not _has_detail(center, points, quads):
            continue
        chosen.append(points)
        if len(chosen) >= 24:
            break
    if not chosen and len(quads) <= 1 and (not quads or cv.contourArea(quads[0]) < gray.size * .30):
        points = _sleeved_card(gray)
        if points is not None:
            crop = full_detail(thumb, points, limit=340)
            if _has_detail(crop[20:-20, 14:-14], points, quads):
                chosen.append(points)
    for points in _order_rows(chosen):
        yield _trim_protrusion(points, quads) / scale


def tracking_sample(crop):
    """A small luminance map for matching adjacent views, independent of exposure."""
    from base64 import b64encode

    gray = cv.cvtColor(crop, cv.COLOR_BGR2GRAY)
    small = cv.resize(gray, (32, 44), interpolation=cv.INTER_AREA)
    # Compare sharpness at constant scale so getting closer or bringing a
    # sleeve into focus triggers a fresh read, even for familiar artwork.
    detail = cv.resize(gray, (192, 268), interpolation=cv.INTER_AREA)
    center = detail[22:-22, 16:-16]
    sharpness = cv.absdiff(center, cv.GaussianBlur(center, (5, 5), 1.)).mean()
    return dict(luma=b64encode(small).decode("ascii"), detail=round(float(sharpness), 2),
                width=gray.shape[1])


def pockets(frame):
    for points in locate(frame):
        # Include the collector line even when only an inner rim was visible.
        center = points.mean(axis=0)
        expanded = center + (points - center) * 1.085
        crop = full_detail(frame, expanded, limit=1800)
        yield np.round(points / np.float32(frame.shape[1::-1]), 5).tolist(), crop
