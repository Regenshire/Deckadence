"""Train a small local classifier for visible printing marks using cached originals."""
from argparse import ArgumentParser
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import os
from pathlib import Path
import sqlite3

import numpy as np
from PIL import Image
from .marks import KINDS, WINDOWS, kind, patches
from .train_visual import PATTERN


def partition(database, cache):
    files = {p.name[:36]:p for p in sorted(cache.iterdir())
             if PATTERN.fullmatch(p.name) and not p.is_symlink()}
    with closing(sqlite3.connect(database.resolve().as_uri()+"?mode=ro",uri=True)) as db:
        records = [(uid,name,KINDS.index(kind(code,promos))) for uid,name,code,promos in db.execute(
            """SELECT card_uuid,card_name,set_code,promo_types_json FROM chaos_cards
               WHERE layout='normal' AND frame_version='2015' ORDER BY card_uuid""")
                   if uid in files]
    rng = np.random.default_rng(824)
    names = sorted({name for _,name,_ in records})
    rng.shuffle(names)
    unseen = set(names[:len(names)//5])
    marked = [(uid,name,y) for uid,name,y in records if y]
    related = {name for _,name,_ in marked}
    # Prefer the unmarked original as a hard negative. Separate the split by
    # name first, keeping every printing of a validation card out of training.
    plain = [item for item in records if not item[2]]
    rng.shuffle(plain)
    plain.sort(key=lambda row:row[1] not in related)
    selected = marked + plain[:len(marked)]
    rng.shuffle(selected)

    return files, selected, unseen


def examples(database, cache, workers):
    return collect(*partition(database,cache), workers)


def collect(files, selected, unseen, workers, windows=WINDOWS):
    def read(row):
        try:
            with Image.open(files[row[0]]) as image:
                if min(image.size) < 180 or image.width*image.height > 16_000_000:
                    return None
                return patches(image,margin=True,windows=windows)
        except (OSError,ValueError,Image.DecompressionBombError):
            return None

    data = np.empty((len(selected),96,96,9),np.uint8)
    labels, val = [], []
    with ThreadPoolExecutor(max_workers=workers) as pool:
        for i,(row,sample) in enumerate(zip(selected,pool.map(read,selected))):
            if sample is not None:
                data[len(labels)] = sample
                labels.append(row[2])
                val.append(row[1] in unseen)
            if i % 2500 == 0:
                print("Read",i,"of",len(selected),flush=True)
    return data[:len(labels)],np.array(labels),np.array(val)


def train(data, labels, val, output, epochs, batch, kinds=KINDS, windows=WINDOWS):
    import torch
    import torch.nn as nn
    import torch.nn.functional as F
    from torch.nn.utils.fusion import fuse_conv_bn_eval
    if val.sum()<batch or (~val).sum()<batch*2 or len(set(labels[~val]))!=len(kinds):
        raise ValueError("Insufficient marked and unmarked local examples")
    torch.manual_seed(745)
    device = "cuda" if torch.cuda.is_available() else "cpu"
    torch.set_float32_matmul_precision("high")
    print("Training",device,"training labels",Counter(labels[~val].tolist()),
          "held out",Counter(labels[val].tolist()),flush=True)
    layers=[]
    for before,after in [(9,32),(32,48),(48,64),(64,96)]:
        layers += [nn.Conv2d(before,after,4,2,1,bias=False),nn.BatchNorm2d(after),nn.ReLU()]
    model=nn.Sequential(*layers,nn.Flatten(),nn.Linear(96*4*4,len(kinds))).to(
        device,memory_format=torch.channels_last)
    samples=torch.as_tensor(data,device=device).permute(0,3,1,2)
    target=torch.as_tensor(labels,dtype=torch.long,device=device)
    train_ids=torch.as_tensor(np.flatnonzero(~val),device=device)
    test_ids=torch.as_tensor(np.flatnonzero(val),device=device)
    steps=len(train_ids)//batch
    opt=torch.optim.AdamW(model.parameters(),lr=.003)
    schedule=torch.optim.lr_scheduler.OneCycleLR(opt,.003,steps_per_epoch=steps,epochs=epochs)

    # Each patch's displacement follows from the same whole-card motion.
    # A 10 px error is much larger at the tiny List corner than across the art.
    regions = torch.tensor(windows,dtype=torch.float32,device=device)
    sizes = regions[:,2:]-regions[:,:2]
    centers = (regions[:,2:]+regions[:,:2])*.5 - torch.tensor([336,468],device=device)

    def perturb(x):
        n=len(x)
        def noise(*dims):
            return torch.rand(n,*dims,device=device)*2-1
        angle=noise()*.052
        a,b=angle.cos()*(1+.056*noise()),angle.sin()
        linear=torch.stack((a,b,-b,a),1).view(n,2,2)
        shift=torch.stack((noise()*14,noise()*18),1)
        offset=centers@linear.transpose(1,2)-centers+shift[:,None,:]
        affine=torch.cat((linear[:,None].expand(-1,3,-1,-1),
                           (2*offset/sizes)[:,:,:,None]),3).reshape(n*3,2,3)/1.5
        grid=F.affine_grid(affine,(n*3,3,64,64),align_corners=False)
        tiles=F.grid_sample(x.reshape(n*3,3,96,96),grid,align_corners=False)
        blur=(.5+.5*noise(1,1,1)).repeat_interleave(3,dim=0)
        tiles=torch.lerp(tiles,F.avg_pool2d(tiles,3,stride=1,padding=1),blur)
        # The footer window spans fewer sensor pixels, making its blur stronger.
        kernel=torch.tensor([.35,.29,.96],device=device).repeat(n).view(-1,1,1,1)
        tiles=torch.lerp(tiles,F.avg_pool2d(tiles,5,stride=1,padding=2),blur**2*kernel)
        x=tiles.reshape(n,9,64,64)
        tone=(1+.13*noise(3,1,1)).repeat(1,3,1,1)
        x=x*tone*(1+.23*noise(1,1,1))+.13*noise(1,1,1)
        return (x+torch.randn_like(x)*.018).clamp(0,1)

    def classify(ids):
        x=perturb(samples[ids].float()/255)
        dims=(1,2,3)
        return model((x-x.mean(dims,keepdim=True))/(x.std(dims,keepdim=True,unbiased=False)+.10))

    for epoch in range(epochs):
        model.train()
        order=torch.randperm(len(train_ids),device=device)[:steps*batch]
        for group in order.view(-1,batch):
            ids=train_ids[group]
            opt.zero_grad(set_to_none=True)
            with torch.autocast(device,dtype=torch.bfloat16,enabled=device=="cuda"):
                loss=F.cross_entropy(classify(ids),target[ids])
            loss.backward()
            opt.step()
            schedule.step()
        if (epoch+1)%5==0 or epoch==epochs-1:
            model.eval()
            with torch.no_grad():
                scores=torch.cat([classify(chunk).softmax(1) for chunk in test_ids.split(batch)])
                confidence,pred=scores.max(1)
                truth=target[test_ids]
                sure=confidence>=.97
                good=pred==truth
                print(f"Epoch {epoch+1} held-out augmented {good.sum().item()}/{len(good)} "
                      f"high scores {sure.sum().item()} errors {(sure & ~good).sum().item()}",flush=True)
                if epoch==epochs-1:
                    print("Rows true, columns inferred",torch.bincount(
                        truth*len(kinds)+pred,minlength=len(kinds)**2).view(len(kinds),len(kinds)).tolist(),flush=True)
    weights=dict(version=np.array(1),kinds=np.array(kinds))
    for i,j in enumerate((0,3,6,9,13)):
        layer=model[j] if j==13 else fuse_conv_bn_eval(model[j],model[j+1])
        weights[f"w{i}"]=layer.weight.detach().cpu().numpy()
        weights[f"b{i}"]=layer.bias.detach().cpu().numpy()
    output.parent.mkdir(parents=True,exist_ok=True)
    tmp=output.with_suffix(".tmp.npz")
    np.savez(tmp,**weights)
    os.replace(tmp,output)
    from .models import record_training
    record_training(output)
    print("Saved",output)


def evaluate(database,cache,output):
    """Exercise the deployed inference path on transformed, held-out card images."""
    import cv2 as cv
    from .marks import detect, model
    weights = model(output)
    if weights is None:
        raise ValueError("No trained stamp model found.")
    rng = np.random.default_rng(527143)
    grid = np.zeros((4,4),np.int32)
    files,selected,unseen = partition(database,cache)
    for uid,name,y in selected:
        if name not in unseen:
            continue
        path = files[uid]
        im=cv.imdecode(np.frombuffer(path.read_bytes(),np.uint8),cv.IMREAD_COLOR)
        if im is None:
            continue
        w=int(rng.uniform(375,773));h=round(w*936/672)
        photo=cv.resize(im,(w,h),interpolation=cv.INTER_AREA)
        matrix=cv.getRotationMatrix2D((w*.5,h*.5),rng.uniform(-2,2),rng.uniform(.96,1.035))
        matrix[:,2]+=np.array([w,h])*rng.uniform(-.016,.016,2)
        photo=cv.warpAffine(photo,matrix,(w,h),borderMode=cv.BORDER_REPLICATE)
        photo=cv.convertScaleAbs(photo,alpha=rng.uniform(.78,1.18),beta=rng.uniform(0,16))
        photo=cv.GaussianBlur(photo,(7,7),rng.uniform(.35,1.9))
        photo=cv.imdecode(cv.imencode(".jpg",photo,[cv.IMWRITE_JPEG_QUALITY,83])[1],cv.IMREAD_COLOR)
        predicted=detect(photo,.075,weights)
        grid[y,KINDS.index(predicted) if predicted else 0]+=1
    print("Rows are the four library labels", KINDS)
    print("Columns are abstained, promo stamp, date stamp, List symbol")
    print(grid)


if __name__=="__main__":
    from .models import STAMPS, model_directory
    parser=ArgumentParser(description=__doc__)
    parser.add_argument("--cache",type=Path,default=Path("data/chaos_image_cache"))
    parser.add_argument("--output",type=Path,default=model_directory() / STAMPS)
    parser.add_argument("--workers",type=int,default=6)
    parser.add_argument("--epochs",type=int,default=35)
    parser.add_argument("--batch",type=int,default=192)
    parser.add_argument("--evaluate",action="store_true",help="Check the local model on transformed held-out names")
    args=parser.parse_args()
    if args.evaluate:
        evaluate(Path("cards.db"),args.cache,args.output)
    else:
        train(*examples(Path("cards.db"),args.cache,args.workers),args.output,args.epochs,args.batch)

