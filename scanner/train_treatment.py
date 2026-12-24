"""Learn the shape of the illustration border from matched pairs in the local cache."""
from argparse import ArgumentParser
from contextlib import closing
import json
from pathlib import Path
import sqlite3

import numpy as np

from .train_marks import collect, train
from .train_visual import PATTERN
from .treatment import KINDS, WINDOWS


def pairs(database,cache):
    files = {p.name[:36]:p for p in sorted(cache.iterdir())
             if PATTERN.fullmatch(p.name) and not p.is_symlink()}
    groups = {}
    with closing(sqlite3.connect(database.resolve().as_uri()+"?mode=ro",uri=True)) as db:
        rows=db.execute("""SELECT card_uuid,card_name,set_code,scryfall_illustration_id,frame_effects_json
                           FROM chaos_cards WHERE layout='normal' AND frame_version='2015'
                           AND border_color='black' ORDER BY card_uuid""")
        for uid,name,code,art,effects in rows:
            if uid not in files or not art:
                continue
            flags=set(json.loads(effects or "[]"))
            if flags-{"extendedart","legendary","enchantment"}:
                continue
            label=int("extendedart" in flags)
            groups.setdefault((name,code,art),{}).setdefault(label,uid)
    # Keep the card identity, illustration, and expansion identical across
    # both labels. A model memorizing a title cannot solve this task.
    selected = [(pair[label],name,label) for (name,_,_),pair in groups.items()
                if len(pair)==2 for label in (0,1)]
    rng=np.random.default_rng(26641)
    names=sorted({name for _,name,_ in selected})
    rng.shuffle(names)
    unseen=set(names[:len(names)//5])
    rng.shuffle(selected)
    return files,selected,unseen


def evaluate(database,cache,output):
    """Run unmodified inference on a separate transformation of each reserved pair."""
    import cv2 as cv
    from .marks import model
    from .treatment import classify
    weights=model(output,KINDS)
    if weights is None:
        raise ValueError("No treatment model found")
    files,items,unseen=pairs(database,cache)
    grid=np.zeros((2,3),np.int32)
    rng=np.random.default_rng(98725)
    for uid,name,label in items:
        if name not in unseen:continue
        im=cv.imdecode(np.frombuffer(files[uid].read_bytes(),np.uint8),cv.IMREAD_COLOR)
        w=int(rng.uniform(160,755));h=round(w*936/672)
        view=cv.resize(im,(w,h),interpolation=cv.INTER_AREA)
        mat=cv.getRotationMatrix2D((w*.5,h*.5),rng.uniform(-2,2),rng.uniform(.975,1.03))
        mat[:,2]+=np.array([w,h])*rng.uniform(-.017,.017,2)
        view=cv.warpAffine(view,mat,(w,h),borderMode=cv.BORDER_REPLICATE)
        view=cv.convertScaleAbs(view,alpha=rng.uniform(.8,1.15),beta=rng.uniform(0,10))
        view=cv.GaussianBlur(view,(7,7),rng.uniform(.3,1.7))
        view=cv.imdecode(cv.imencode(".jpg",view,[cv.IMWRITE_JPEG_QUALITY,84])[1],cv.IMREAD_COLOR)
        result=classify(view,weights)
        grid[label,KINDS.index(result) if result else 2]+=1
    print('Rows regular extended, columns regular extended abstain',grid.tolist(),len(unseen))


if __name__=="__main__":
    from .models import TREATMENT, model_directory
    parser=ArgumentParser(description=__doc__)
    parser.add_argument("--cache",type=Path,default=Path("data/chaos_image_cache"))
    parser.add_argument("--output",type=Path,default=model_directory() / TREATMENT)
    parser.add_argument("--epochs",type=int,default=30)
    parser.add_argument("--evaluate",action="store_true",help="Check predictions on held-out pairs")
    args=parser.parse_args()
    if args.evaluate:
        evaluate(Path("cards.db"),args.cache,args.output)
    else:
        data=collect(*pairs(Path("cards.db"),args.cache),6,WINDOWS)
        train(*data,args.output,args.epochs,128,KINDS,WINDOWS)

