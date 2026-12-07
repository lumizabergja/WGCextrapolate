"""Initial HUD location model: human-reviewed bounding boxes, not true segmentation.
No deployment, no claims of exact HUD pixels or weapon/hand detection.
"""
import json, zipfile, hashlib
from pathlib import Path
import numpy as np, cv2, torch
from torch import nn
from torch.utils.data import TensorDataset,DataLoader
from huggingface_hub import hf_hub_download
torch.manual_seed(271);torch.set_num_threads(4);cv2.setNumThreads(1)
OUT=Path("hud-v2-results");OUT.mkdir(exist_ok=True)
REPO="shuaishuaicdp/HUD-Image-Detection"
def download(n):return hf_hub_download(REPO,n,repo_type="dataset")
rows=[json.loads(l) for l in Path(download("metadata.jsonl")).read_text().splitlines() if l.strip()]
z=zipfile.ZipFile(download("images.zip"))
images={n for n in z.namelist() if n.lower().endswith((".jpg",".png",".jpeg"))}
bybase={}
for n in images:bybase.setdefault(Path(n).name,[]).append(n)
def nodes(o):
    if isinstance(o,dict):
        yield o
        for k,v in o.items():
            if k!="model_suggestion":yield from nodes(v)
    elif isinstance(o,list):
        for v in o:yield from nodes(v)
def strings(o):
    if isinstance(o,str):yield o
    elif isinstance(o,dict):
        for k,v in o.items():
            if k!="model_suggestion":yield from strings(v)
    elif isinstance(o,list):
        for v in o:yield from strings(v)
W,H=480,270
data={k:[] for k in ("train","val","test")};manifest=[]
for row in rows:
    path=None
    for value in strings(row):
        n=value.replace("\\","/").lstrip("./")
        if n in images:path=n;break
        if "images/"+n in images:path="images/"+n;break
        b=bybase.get(Path(n).name,[])
        if len(b)==1:path=b[0];break
    if not path:continue
    game=str(row.get("game_id") or Path(path).parent.name)
    key=int(hashlib.sha256(game.encode()).hexdigest()[:8],16)%10
    split="train" if key<7 else ("val" if key==7 else "test")
    im=cv2.imdecode(np.frombuffer(z.read(path),np.uint8),cv2.IMREAD_COLOR)
    if im is None:continue
    ih,iw=im.shape[:2]
    mask=np.zeros((H,W),np.uint8)
    boxes=[];crossboxes=[]
    for el in nodes(row):
        b=el.get("bbox_xyxy")
        if not isinstance(b,(list,tuple)) or len(b)!=4:continue
        label_values=list(strings({k:v for k,v in el.items() if k not in ("model_suggestion","bbox_xyxy")}))
        cross=any(v.lower().strip()=="crosshair" for v in label_values)
        x1,y1,x2,y2=map(float,b)
        if not np.isfinite([x1,y1,x2,y2]).all() or x2<=x1 or y2<=y1:continue
        x1,y1,x2,y2=np.clip([x1,y1,x2,y2],[0,0,0,0],[iw-1,ih-1,iw-1,ih-1])
        if cross:crossboxes.append((x1,y1,x2,y2))
        else:
            boxes.append((x1,y1,x2,y2))
            mask[int(y1*H/ih):int(y2*H/ih)+1,int(x1*W/iw):int(x2*W/iw)+1]=1
    if not boxes and not crossboxes:continue
    x=cv2.resize(im,(W,H),interpolation=cv2.INTER_AREA)[:,:,::-1].copy().transpose(2,0,1)
    data[split].append((x,mask[None]))
    manifest.append(dict(game=game,split=split,file=path,boxes=len(boxes),crosshairs=len(crossboxes)))
    # Native-density crop around screen center plus off-center annotated reticles.
    # Train only on crops permitted at inference (center ROI), not oracle positives.
    # Report how many labeled crosshairs lie outside the region.
    # Crop 192x192 source pixels, never rescale a 1px crosshair to zero.
    center=np.array([iw//2,ih//2]); size=192
    pad=np.pad(im,((96,96),(96,96),(0,0)),mode="edge")
    crop=pad[center[1]:center[1]+size,center[0]:center[0]+size]
    cm=np.zeros((size,size),np.uint8)
    for x1,y1,x2,y2 in crossboxes:
        x1-=center[0]-96;x2-=center[0]-96;y1-=center[1]-96;y2-=center[1]-96
        if x2<0 or y2<0 or x1>=size or y1>=size:continue
        x1,x2=np.clip([x1,x2],0,size-1).astype(int);y1,y2=np.clip([y1,y2],0,size-1).astype(int)
        cm[y1:y2+1,x1:x2+1]=1
    if "cross_data" not in globals():cross_data={k:[] for k in data}
    cross_data[split].append((crop[:,:,::-1].copy().transpose(2,0,1),cm[None]))
(OUT/"manifest.json").write_text(json.dumps(manifest,indent=2))
class Net(nn.Module):
    def __init__(self,small=False):
        super().__init__()
        # Larger receptive field for HUD, full stride-one for tiny reticle ROI.
        stride=1 if small else 2
        self.stem=nn.Sequential(nn.Conv2d(5,16,3,stride=stride,padding=1),nn.SiLU(),
          nn.Conv2d(16,16,3,padding=1,groups=16),nn.Conv2d(16,24,1),nn.SiLU())
        self.context=nn.Sequential(nn.Conv2d(24,24,3,stride=2,padding=1,groups=24),nn.Conv2d(24,32,1),nn.SiLU(),
          nn.Conv2d(32,32,3,padding=2,dilation=2,groups=32),nn.Conv2d(32,24,1),nn.SiLU())
        self.head=nn.Sequential(nn.Conv2d(48,16,1),nn.SiLU(),nn.Conv2d(16,1,1))
    def forward(self,x):
        b,c,h,w=x.shape
        yy,xx=torch.meshgrid(torch.linspace(-1,1,h,device=x.device),torch.linspace(-1,1,w,device=x.device),indexing="ij")
        q=torch.stack((xx,yy))[None].expand(b,-1,-1,-1)
        f=self.stem(torch.cat((x,q),1))
        z=nn.functional.interpolate(self.context(f),size=f.shape[-2:],mode="bilinear",align_corners=False)
        return nn.functional.interpolate(self.head(torch.cat((f,z),1)),size=(h,w),mode="bilinear",align_corners=False)
def run(kind,d,small,epochs):
    for k,v in d.items():
        if len(v)<30 or sum(bool(y.any()) for x,y in v)<5:raise RuntimeError("Insufficient positives "+kind+" "+k)
    loaders={}
    for k,v in d.items():
        x,y=zip(*v)
        ds=TensorDataset(torch.from_numpy(np.stack(x)),torch.from_numpy(np.stack(y)))
        sampler=None
        if k=="train" and small:
            weights=torch.tensor([4. if m.any() else 1. for m in y],dtype=torch.double)
            sampler=torch.utils.data.WeightedRandomSampler(weights,len(weights),replacement=True)
        loaders[k]=DataLoader(ds,batch_size=8,shuffle=k=="train" and sampler is None,sampler=sampler)
    model=Net(small);opt=torch.optim.AdamW(model.parameters(),lr=.002,weight_decay=.0001)
    thresholds=[.05,.1,.15,.2,.3,.4,.5,.6,.7,.8,.9]
    def score(k):
        model.eval(); inter=np.zeros(len(thresholds));union=inter.copy();pred=inter.copy();pos=0.
        with torch.no_grad():
            for x,y in loaders[k]:
                p=model(x.float()/255).sigmoid();y=y.bool();pos+=y.sum().item()
                for i,t in enumerate(thresholds):
                    q=p>t;inter[i]+=(q&y).sum().item();union[i]+=(q|y).sum().item();pred[i]+=q.sum().item()
        return inter/np.maximum(union,1),inter/max(pos,1),inter/np.maximum(pred,1)
    best=-1;state=None;selected=0;best_epoch=0
    for epoch in range(epochs):
        model.train()
        for x,y in loaders["train"]:
            x=x.float()/255;y=y.float()
            # Mild photometric augmentation only, preserving label alignment.
            x=(x*(.8+.4*torch.rand(x.shape[0],1,1,1))+.06*(torch.rand(x.shape[0],1,1,1)-.5)).clamp(0,1)
            if torch.rand(())<.5:x=x.flip(-1);y=y.flip(-1)
            opt.zero_grad(set_to_none=True);logits=model(x);p=logits.sigmoid()
            # Class-balanced focal BCE; normalize positives separately.
            loss=nn.functional.binary_cross_entropy_with_logits(logits,y,reduction="none")
            focal=torch.where(y>0,(1-p).square(),p.square())*loss
            pos=(focal*y).sum()/y.sum().clamp_min(1)
            neg=(focal*(1-y)).sum()/(1-y).sum().clamp_min(1)
            dice=1-((2*(p*y).sum()+1)/((p+y).sum()+1))
            (pos+neg+dice).backward();opt.step()
        iou,rec,prec=score("val")
        # Prefer recall but punish large false positive masks.
        f2=5*rec*prec/np.maximum(4*prec+rec,1e-9)
        i=int(f2.argmax())
        if f2[i]>best:best=float(f2[i]);selected=i;best_epoch=epoch+1;state={k:v.detach().clone() for k,v in model.state_dict().items()}
        print(kind,epoch+1,"val",thresholds[i],float(iou[i]),float(rec[i]),float(prec[i]),flush=True)
    model.load_state_dict(state);iou,rec,prec=score("test")
    metrics=dict(kind=kind,threshold=thresholds[selected],epoch=best_epoch,test_box_mask_iou=float(iou[selected]),test_box_pixel_recall=float(rec[selected]),test_box_pixel_precision=float(prec[selected]),parameters=sum(p.numel() for p in model.parameters()),images={k:len(v) for k,v in d.items()},positive_images={k:sum(bool(y.any()) for x,y in v) for k,v in d.items()},limitations="Weak box labels, not pixel-accurate alpha; center crop crosshair only; not GPU benchmark.")
    # No runtime deployment on these metrics alone.
    (OUT/(kind+"_metrics.json")).write_text(json.dumps(metrics,indent=2))
    torch.save(dict(state_dict=state,metrics=metrics),OUT/(kind+".pt"))
    print(json.dumps(metrics,indent=2),flush=True)
run("crosshair",cross_data,True,16)
run("hud",data,False,16)
