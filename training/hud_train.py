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
OUT=Path("hud-results");OUT.mkdir(exist_ok=True)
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
W,H=320,180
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
    mask=np.zeros((2,H,W),np.uint8)
    nboxes=0;ncross=0
    for el in nodes(row):
        b=el.get("bbox_xyxy")
        if not isinstance(b,(list,tuple)) or len(b)!=4:continue
        label_values=list(strings({k:v for k,v in el.items() if k not in ("model_suggestion","bbox_xyxy")}))
        cross=any(v.lower().strip()=="crosshair" for v in label_values)
        channel=1 if cross else 0
        x1,y1,x2,y2=map(float,b)
        if x2<x1 or y2<y1:continue
        x1=int(np.clip(np.floor(x1*W/iw),0,W-1));x2=int(np.clip(np.floor(x2*W/iw),0,W-1))
        y1=int(np.clip(np.floor(y1*H/ih),0,H-1));y2=int(np.clip(np.floor(y2*H/ih),0,H-1))
        mask[channel,y1:y2+1,x1:x2+1]=1;nboxes+=1;ncross+=int(cross)
    if not nboxes:continue
    x=cv2.resize(im,(W,H),interpolation=cv2.INTER_AREA)[:,:,::-1].copy().transpose(2,0,1)
    data[split].append((x,mask))
    manifest.append(dict(game=game,split=split,file=path,boxes=nboxes,crosshairs=ncross))
(OUT/"manifest.json").write_text(json.dumps(manifest,indent=2))
for k,v in data.items():
    if len(v)<30 or sum(m["crosshairs"] for m in manifest if m["split"]==k)<5:
        raise RuntimeError("Insufficient usable annotated images/crosshairs in "+k)
class MaskNet(nn.Module):
    def __init__(self):
        super().__init__()
        self.net=nn.Sequential(nn.Conv2d(5,12,3,stride=2,padding=1),nn.SiLU(),
          nn.Conv2d(12,12,3,padding=1,groups=12),nn.Conv2d(12,20,1),nn.SiLU(),
          nn.Conv2d(20,20,3,padding=1,groups=20),nn.Conv2d(20,16,1),nn.SiLU(),nn.Conv2d(16,2,1))
    def forward(self,x):
        # Coordinates supply useful HUD priors; image features still used.
        b,c,h,w=x.shape
        yy,xx=torch.meshgrid(torch.linspace(-1,1,h,device=x.device),torch.linspace(-1,1,w,device=x.device),indexing="ij")
        q=torch.stack((xx,yy))[None].expand(b,-1,-1,-1)
        return nn.functional.interpolate(self.net(torch.cat((x,q),1)),size=(h,w),mode="bilinear",align_corners=False)
def loader(k):
    x,y=zip(*data[k])
    return DataLoader(TensorDataset(torch.from_numpy(np.stack(x)),torch.from_numpy(np.stack(y))),batch_size=12,shuffle=k=="train")
loaders={k:loader(k) for k in data}
model=MaskNet();opt=torch.optim.AdamW(model.parameters(),lr=.002)
def score(k):
    model.eval();inter=torch.zeros(2);union=torch.zeros(2);tp=torch.zeros(2);pos=torch.zeros(2)
    with torch.no_grad():
        for x,y in loaders[k]:
            p=model(x.float()/255).sigmoid()>.5;y=y.bool()
            inter+=(p&y).sum((0,2,3));union+=(p|y).sum((0,2,3));tp+=(p&y).sum((0,2,3));pos+=y.sum((0,2,3))
    return (inter/union.clamp_min(1)).tolist(),(tp/pos.clamp_min(1)).tolist()
best=-1;state=None
for epoch in range(10):
    model.train()
    for x,y in loaders["train"]:
        opt.zero_grad(set_to_none=True);pred=model(x.float()/255);y=y.float()
        loss=nn.functional.binary_cross_entropy_with_logits(pred,y,pos_weight=torch.tensor([4.,35.]).reshape(2,1,1))
        p=pred.sigmoid();dice=1-((2*(p*y).sum((0,2,3))+1)/((p+y).sum((0,2,3))+1)).mean()
        (loss+dice).backward();opt.step()
    iou,recall=score("val");s=sum(iou)/2
    if s>best:best=s;state={k:v.detach().clone() for k,v in model.state_dict().items()}
    print("epoch",epoch+1,"validation box mask IoU",iou,"recall",recall,flush=True)
model.load_state_dict(state);iou,recall=score("test")
result=dict(images={k:len(v) for k,v in data.items()},test_box_mask_iou=iou,test_box_pixel_recall=recall,
 classes=["HUD","crosshair"],parameters=sum(p.numel() for p in model.parameters()),
 limitations="Weak rectangle supervision, not true native-pixel protection. No weapon, hand, cursor or LoL-specific validation. Research only.")
(OUT/"metrics.json").write_text(json.dumps(result,indent=2))
torch.save(dict(state_dict=state,metrics=result),OUT/"hud_location.pt")
print(json.dumps(result,indent=2),flush=True)
