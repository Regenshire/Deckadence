"""Differentiate ordinary and extended art for same-illustration review candidates."""
import cv2 as cv
import numpy as np
from PIL import Image

from .marks import scores

KINDS = ("regular", "extendedart")
# Inspect both side borders and the transition into the rules box.
WINDOWS = ((0,94,150,535), (522,94,672,535), (10,403,662,624))


def classify(photo, weights):
    """Ask both a full-size image and a slightly different crop to agree."""
    if weights is None or min(photo.shape[:2]) < 144:
        return None
    height,width = photo.shape[:2]
    image = Image.fromarray(cv.cvtColor(photo, cv.COLOR_BGR2RGB))
    inset=(round(width*.012),round(height*.012),round(width*.988),round(height*.988))
    values=scores([image,image.crop(inset)],weights,WINDOWS)
    index=int(values[0].argmax())
    return KINDS[index] if values[:,index].min()>=.97 else None


def framed(photo,top,layout):
    """Locate an already recognized card without treating the desk as its border."""
    import cv2 as cv
    from .camera import CardDetector, rectify
    h,w = photo.shape[:2]
    if .051 <= top <= .096:
        return photo
    # A patterned background may obscure the outside corner at one sampling
    # resolution. Verify that the outline encloses the same detected title.
    for height in (min(780,h),365):
        scale=height/h
        mini=cv.resize(photo,None,fx=scale,fy=scale,interpolation=cv.INTER_AREA)
        view=CardDetector().detect(mini)
        if view.corners is None or view.state not in ("card","blurred"):
            continue
        x,y,bw,bh=cv.boundingRect(view.corners)
        if bh>=height*.42 and abs((y+.075*bh)/height-top)<.04:
            return rectify(photo,view.corners/scale)
    if layout and "footer" in layout:
        left,bottom=layout["footer"]
        scale=(bottom-top)/.875
        x,y=left-.065*scale,top-.075*scale
        if .42<scale<=1.03 and min(x,y)>-.03 and max(x,y)+scale<1.03:
            return photo[max(0,round(y*h)):round((y+scale)*h),
                         max(0,round(x*w)):round((x+scale)*w)]
    return None


def prefer(items,variants,similarities,photo,top,layout,weights):
    """Apply only to a close decision within one set and one illustration."""
    if not items or weights is None:
        return items
    first=items[0]
    best=variants.get(first["card_uuid"])
    if best is None:
        return items
    options=[item for item in items[1:] if
             variants.get(item["card_uuid"])==(best[0],best[1],not best[2])]
    if len(options)!=1:
        return items
    other=options[0]
    def number_score(item):
        return similarities.get((item["set_code"],item["collector_number"]),(0,))[0]
    if number_score(first)-number_score(other)>.055:
        return items
    target=framed(photo,top,layout)
    if target is None:
        return items
    decision=classify(target,weights)
    if decision!=KINDS[int(not best[2])]:
        return items
    return [other, *(item for item in items if item is not other)]

