"""Compare enlarged printed identifiers as weak evidence for ordering a review list."""
from functools import lru_cache
from pathlib import Path
import re

import cv2 as cv
import numpy as np
from PIL import Image, ImageDraw, ImageFont


@lru_cache(maxsize=1)
def _font():
    from paths import get_static_dir
    path = Path(get_static_dir()) / "fonts" / "Gotham-Medium.otf"
    return ImageFont.truetype(str(path), 36) if path.is_file() else None


def _word(text, width, height=12):
    font = _font()
    l,t,r,b = font.getbbox(text)
    image = Image.new("L", (r-l, b-t))
    ImageDraw.Draw(image).text((-l,-t), text, fill=255, font=font)
    return cv.resize(np.asarray(image), (width,height), interpolation=cv.INTER_AREA)


@lru_cache(maxsize=512)
def _template(code, number, rarity, modern):
    img = np.zeros((40,86), np.uint8)
    # The pre-2023 fractional style also occurs with a number only.
    if modern:
        img[5:17,5:17] = _word(rarity, 12)
        img[5:17,24:71] = _word(number.zfill(4), 47)
    else:
        img[5:17,5:37] = _word(number.zfill(3),32)
    img[23:35,5:41] = _word(code,36)
    img[23:35,57:81] = _word("EN",24)
    return cv.GaussianBlur(img,(9,9),1.6)


def compare(image, candidates, top):
    """Search the lower-left area at several magnifications. Never decide a finish."""
    if not candidates or not _font():
        return {}
    gray = cv.cvtColor(image, cv.COLOR_BGR2GRAY)
    gray = cv.resize(gray,(672,936),interpolation=cv.INTER_CUBIC)
    start = int(max(.52,top+.36)*936)
    roi = gray[start:,:355]
    results = {}
    for code,number,rarity,modern in candidates:
        if not rarity:
            continue
        if not (re.fullmatch("[A-Z0-9]{3}",code) and number.isdigit() and len(number)<=4):
            continue
        key = code,number
        target = _template(code,number,rarity,modern)
        for scale in np.arange(.50,1.07,.035):
            # Title center at 7.5% and footer center near 95%.
            pos = round(936*(top+.874*scale))-start
            lo, hi = max(0,pos-58),min(len(roi),pos+58)
            stamp = cv.resize(target,None,fx=scale,fy=scale,interpolation=cv.INTER_AREA)
            if hi-lo <= stamp.shape[0]:
                continue
            scores = cv.matchTemplate(roi[lo:hi], stamp, cv.TM_CCOEFF_NORMED)
            _, peak, _, loc = cv.minMaxLoc(scores)
            if peak>results.get(key,(0,))[0]:
                results[key] = (peak, loc[0], start+loc[1]+lo, round(float(scale),2))
    return results


def _older_counter(photo, hit):
    # In the older format an isolated rarity letter follows the counter.
    # A modern promo label runs further to the right, so require a gap there.
    peak,x,y,scale = hit
    if peak < .64:
        return False
    image = cv.resize(cv.cvtColor(photo,cv.COLOR_BGR2GRAY),(672,936))
    block = image[y:y+round(40*scale),x:x+round(139*scale)]
    if not block.size:
        return False
    line = cv.resize(block,(139,40),interpolation=cv.INTER_CUBIC)[5:17].mean(0)
    amount = max(line[4:36].mean(), 35)
    return line[85:97].mean() > .48*amount and line[108:132].mean() < .23*amount


def rank_printings(photo, database, items, top, support=None, clues=None, layout=None,
                    mark_weights=None, preferred=(), treatment_weights=None):
    """Try visible set codes and collector numbers. Preserve unsupported variants."""
    from contextlib import closing
    import sqlite3
    from .marks import kind, prioritize
    from .treatment import prefer
    import json

    if not items:
        return items
    ids = [item["card_uuid"] for item in items]
    query = """SELECT c.set_code, c.collector_number, c.rarity, s.release_date, c.promo_types_json,
                      c.frame_version, c.layout, c.frame_effects_json, c.border_color,
                      c.card_uuid, c.scryfall_illustration_id
               FROM chaos_cards c JOIN sets s USING(set_code) WHERE card_uuid IN ("""
    with closing(sqlite3.connect(Path(database).resolve().as_uri()+"?mode=ro", uri=True)) as db:
        rows = list(db.execute(query + ",".join("?" for _ in ids) + ")", ids))
        illustrations = {uid: art for *_, uid, art in rows if art}
        labels = {uid:kind(code,promos) for code,_,_,_,promos,frame,layout_name,_,_,uid,_ in rows
                  if frame=="2015" and layout_name=="normal"}
        variants = {}
        for code,_,_,_,_,_,_,effects,border,uid,art in rows:
            if not art or labels.get(uid)!="ordinary" or border!="black":
                continue
            try:
                flags = set(json.loads(effects or "[]"))
            except (ValueError,TypeError):
                continue
            if not flags-{"extendedart","legendary","enchantment"}:
                variants[uid] = (code,art,"extendedart" in flags)
        # Approximate the transition from fractions to padded numbers.
        candidates = [(code, str(num), rarity[:1].upper(), date>="2023-03")
                      for code,num,rarity,date,*_ in rows if date and date>="2014-07" and rarity and num]
    # Compare embeddings against every available reference. Avoid exhaustive
    # glyph fitting on hundreds of editions with the same basic land name.
    support = support or {}
    clues = clues or {}
    similarities = compare(photo, candidates, top) if len(candidates) <= 60 else {}
    # Apply support to every printing sharing that illustration, including
    # missing images. It cannot certify a specific edition by itself.
    by_art = {}
    for uid,value in support.items():
        if uid in illustrations:
            group = illustrations[uid]
            by_art[group] = max(by_art.get(group,-1),value)
    older = bool(similarities) and _older_counter(photo, max(similarities.values()))
    old_codes = {code for code,_,_,modern in candidates if not modern}

    def artwork_and_credits(item):
        uid = item["card_uuid"]
        # Without printed identifiers, use the learned similarity to sort
        # the review gallery. Give shared-art siblings the same group support.
        own = support.get(uid,0)
        group = max(own, by_art.get(illustrations.get(uid),0))
        context = set(clues.get(uid,()))
        hints = .085*("artist" in context) + .060*("release_year" in context) + .025*("border" in context)
        return (max(0,group-.68) + hints, own if own > .68 else 0)

    def score(item):
        key = item["set_code"],item["collector_number"]
        peak = similarities.get(key,(0,))[0]
        art = by_art.get(illustrations.get(item["card_uuid"]))
        # A known visual contradiction weakens a suggestion, but is not a
        # reason to discard it. No cached comparison leaves the score neutral.
        if art is not None:
            peak += .085 if art >= .82 else -.045 if art < .22 else 0
        if older and key[0] in old_codes:
            peak += .085
        return peak
    if not similarities or max(value[0] for value in similarities.values()) < .64:
        ordered = sorted(items,key=artwork_and_credits,reverse=True)
    else:
        if layout is not None:
            peak,x,y,scale = max(similarities.values())
            layout["footer"] = ((x+5*scale)/672, (y+20*scale)/936)
        ordered = sorted(items,key=lambda item:(score(item),artwork_and_credits(item)),reverse=True)
    # A promo or List printing normally retains the base set and collector
    # digits. Test for a mark in the family supported by the strict reader.
    priority = {v["card_uuid"]:i for i,v in enumerate(preferred)}
    if priority:
        ordered.sort(key=lambda v: priority.get(v["card_uuid"],len(priority)))
    else:
        ordered = prefer(ordered,variants,similarities,photo,top,layout,treatment_weights)
    return prioritize(ordered,labels,photo,top,mark_weights,layout)

