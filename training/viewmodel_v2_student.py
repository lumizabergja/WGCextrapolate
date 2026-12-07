"""Train compact CS2 viewmodel student from independently cached masks."""
import json, numpy as np, torch
from pathlib import Path
from torch import nn
from torch.utils.data import DataLoader,TensorDataset
torch.manual_seed(193);torch.set_num_threads(4)
W,H=384,216
OUT=Path("viewmodel-v2-results");OUT.mkdir(exist_ok=True)
class Net(nn.Module):
    def __init__(self):
        super().__init__()
        self.stem=nn.Sequential(nn.Conv2d(5,16,3,2,1),nn.SiLU(),nn.Conv2d(16,16,3,1,1,groups=16),nn.Conv2d(16,24,1),nn.SiLU())
        self.ctx=nn.Sequential(nn.Conv2d(24,24,3,2,1,groups=24),nn.Conv2d(24,32,1),nn.SiLU(),nn.Conv2d(32,32,3,1,2,dilation=2,groups=32),nn.Conv2d(32,24,1),nn.SiLU())
        self.head=nn.Sequential(nn.Conv2d(48,16,1),nn.SiLU(),nn.Conv2d(16,2,1))
    def forward(self,x):
        b,c,h,w=x.shape
        yy,xx=torch.meshgrid(torch.linspace(-1,1,h,device=x.device),torch.linspace(-1,1,w,device=x.device),indexing="ij")
        a=self.stem(torch.cat([x,torch.stack([xx,yy])[None].expand(b,-1,-1,-1)],1))
        z=nn.functional.interpolate(self.ctx(a),size=a.shape[-2:],mode="bilinear",align_corners=False)
        return nn.functional.interpolate(self.head(torch.cat([a,z],1)),size=(h,w),mode="bilinear",align_corners=False)

data={};video_sets={}
for s in ("train","val","test"):
    root=Path("cache")/("viewmodel-v2-labels-"+s)
    manifest=json.loads((root/"manifest.json").read_text())
    assert all(m["split"]==s for m in manifest)
    video_sets[s]={m["video"] for m in manifest}
    items=[]
    for m in manifest:
        with np.load(root/m["file"],allow_pickle=False) as z:
            items.append(tuple(z[k] for k in ("x","y","known")))
    assert len(video_sets[s])>=2 and np.stack([z[2] for z in items]).sum(0).min()>=3
    data[s]=items
assert not (video_sets["train"]&video_sets["val"] or video_sets["train"]&video_sets["test"] or video_sets["val"]&video_sets["test"])
loaders={}
for k,items in data.items():
    x,y,known=zip(*items)
    loaders[k]=DataLoader(TensorDataset(*(torch.from_numpy(np.stack(q)) for q in (x,y,known))),batch_size=4,shuffle=k=="train")
model=Net();opt=torch.optim.AdamW(model.parameters(),lr=.002,weight_decay=.0001)
def score(k):
    model.eval();inter=torch.zeros(2);union=torch.zeros(2);pos=torch.zeros(2);pred=torch.zeros(2)
    with torch.no_grad():
        for x,y,known in loaders[k]:
            p=model(x.float()/255).sigmoid()>.5;y=y.bool();valid=known.bool()[:,:,None,None]
            inter+=(p&y&valid).sum((0,2,3));union+=((p|y)&valid).sum((0,2,3));pos+=(y&valid).sum((0,2,3));pred+=(p&valid).sum((0,2,3))
    return dict(iou=(inter/union.clamp_min(1)).tolist(),recall=(inter/pos.clamp_min(1)).tolist(),precision=(inter/pred.clamp_min(1)).tolist())
best=-1;state=None;selected=0;history=[]
for epoch in range(24):
    model.train()
    for x,y,known in loaders["train"]:
        x=x.float()/255;y=y.float();valid=known.float()[:,:,None,None]
        if torch.rand(())<.5:x=x.flip(-1);y=y.flip(-1)
        x=(x*(.8+.4*torch.rand(x.shape[0],1,1,1))).clamp(0,1)
        opt.zero_grad(set_to_none=True);logits=model(x);p=logits.sigmoid()
        bce=nn.functional.binary_cross_entropy_with_logits(logits,y,reduction="none")
        loss=(bce*valid*(1+2*y)).sum()/(valid.sum()*H*W).clamp_min(1)
        dice=1-(2*(p*y*valid).sum()+1)/(((p+y)*valid).sum()+1)
        (loss+dice).backward();opt.step()
    m=score("val");v=float(np.mean(m["iou"]))
    if v>best+1e-5:
        best=v;selected=epoch+1;state={k:v.detach().clone() for k,v in model.state_dict().items()}
        torch.save(dict(state_dict=state,epoch=selected,validation=m),OUT/"best.pt")
    torch.save(dict(state_dict=model.state_dict(),optimizer=opt.state_dict(),epoch=epoch+1),OUT/"latest.pt")
    history.append(dict(epoch=epoch+1,validation=m,best_epoch=selected))
    (OUT/"history.json").write_text(json.dumps(history,indent=2))
    print("epoch",epoch+1,"validation",json.dumps(m),"best",selected,flush=True)
    if epoch+1-selected>=6:break
model.load_state_dict(state)
m=dict(classes=["first-person hands/forearms","rendered held viewmodel"],images={k:len(v) for k,v in data.items()},videos={k:len(v) for k,v in video_sets.items()},best_epoch=selected,validation=score("val"),test=score("test"),parameters=sum(p.numel() for p in model.parameters()),limitations="CS2 rendered screenshots with teacher pseudo masks, no human-verified native accuracy or animation test. Unknown classes ignored. No same-test prior checkpoint for improvement comparison. No GPU timing or FG integration.")
(OUT/"metrics.json").write_text(json.dumps(m,indent=2));torch.save(dict(state_dict=state,metrics=m),OUT/"viewmodel.pt");print(json.dumps(m,indent=2),flush=True)
