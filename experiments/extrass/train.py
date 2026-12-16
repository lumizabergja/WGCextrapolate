"""Train from causal RGB triplets and measured backward motion.

Manifest JSONL rows: previous, current, target (image paths), flow (HWC
float32 .npy current->previous pixels), fraction (target time after current /
previous-current interval). Paths are relative to the manifest directory.
Training data should use the same flow estimator planned for deployment.
"""
import argparse
import json
from pathlib import Path
import numpy as np
from PIL import Image
import torch
from torch.utils.data import Dataset, DataLoader
from external_extrass import ExternalExtraSS

class Triplets(Dataset):
    def __init__(self, manifest, h, w):
        self.root=Path(manifest).parent
        self.rows=[json.loads(s) for s in Path(manifest).read_text().splitlines() if s.strip()]
        self.h,self.w=h,w
        if not self.rows:
            raise ValueError("empty dataset")
    def __len__(self):
        return len(self.rows)
    def __getitem__(self,i):
        row=self.rows[i]
        def rgb(key):
            with Image.open(self.root/row[key]) as im:
                return np.asarray(im.convert("RGB"),dtype=np.float32).copy()/255.
        p,c,t=[rgb(k) for k in ("previous","current","target")]
        if p.shape != c.shape or c.shape != t.shape:
            raise ValueError("triplet sizes differ")
        H,W=c.shape[:2]
        f=np.load(self.root/row["flow"],allow_pickle=False).astype(np.float32)
        if f.ndim!=3 or f.shape[-1]!=2 or not np.isfinite(f).all():
            raise ValueError("expected finite HWC backward flow")
        # Flow is in original full-resolution pixels, even for a 2x2 grid.
        f=torch.from_numpy(f).permute(2,0,1)[None]
        f=torch.nn.functional.interpolate(f,size=(self.h,self.w),mode="bilinear",align_corners=False)[0]
        f[0]*=self.w/W
        f[1]*=self.h/H
        def resize(x):
            return torch.nn.functional.interpolate(torch.from_numpy(x).permute(2,0,1)[None],
                size=(self.h,self.w),mode="bilinear",align_corners=False)[0]
        fraction=float(row["fraction"])
        if not .0 < fraction <= 1.25:
            raise ValueError("unsupported extrapolation horizon")
        return resize(p),resize(c),f,torch.tensor(fraction),resize(t)

def run():
    p=argparse.ArgumentParser()
    p.add_argument("--upstream",required=True)
    p.add_argument("--train",required=True)
    p.add_argument("--validation",required=True)
    p.add_argument("--output",default="external_extrass.pt")
    p.add_argument("--height",type=int,default=144)
    p.add_argument("--width",type=int,default=256)
    p.add_argument("--epochs",type=int,default=20)
    p.add_argument("--batch",type=int,default=4)
    a=p.parse_args()
    if a.height%2 or a.width%2 or (a.height//2+8)%16 or (a.width//2)%16:
        p.error("incompatible input dimensions")
    if Path(a.train).resolve()==Path(a.validation).resolve():
        p.error("use separate training and validation manifests")
    torch.manual_seed(21)
    device="cuda" if torch.cuda.is_available() else "cpu"
    model=ExternalExtraSS(a.upstream).to(device)
    opt=torch.optim.AdamW(model.parameters(),lr=1e-4)
    train=DataLoader(Triplets(a.train,a.height,a.width),batch_size=a.batch,shuffle=True)
    val=DataLoader(Triplets(a.validation,a.height,a.width),batch_size=a.batch)
    best=float("inf")
    for e in range(a.epochs):
        model.train()
        for batch in train:
            prev,cur,flow,t,target=[x.to(device) for x in batch]
            opt.zero_grad(set_to_none=True)
            pred=model(prev,cur,flow,t)
            loss=(pred-target).abs().mean()
            if not torch.isfinite(loss):
                raise RuntimeError("nonfinite training loss")
            loss.backward()
            torch.nn.utils.clip_grad_norm_(model.parameters(),1.)
            opt.step()
        model.eval()
        err=anchor=0.; n=0
        with torch.no_grad():
            for batch in val:
                prev,cur,flow,t,target=[x.to(device) for x in batch]
                pred=model(prev,cur,flow,t)
                err+=(pred-target).abs().sum().item()
                anchor+=(cur-target).abs().sum().item()
                n+=target.numel()
        print(f"epoch {e+1}: validation MAE={err/n:.6f}; repeat-anchor MAE={anchor/n:.6f}",flush=True)
        if err/n<best:
            best=err/n
            torch.save(model.state_dict(),a.output)

if __name__=="__main__":
    run()
