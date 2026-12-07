"""Title-specific motion research. Distinct video-level splits; no deployment."""
import sys,json, numpy as np, torch
from pathlib import Path
from torch import nn
from torch.utils.data import DataLoader,TensorDataset
import gameplay_train as g
from focused_sources import sources,sample
game=sys.argv[1];OUT=Path("focused-"+game+"-motion");OUT.mkdir(exist_ok=True)
def split(i):return ("val" if i%5==0 else "test" if i%5==1 else "train")
data={s:[] for s in ("train","val","test")};manifest=[]
for i,(name,entry) in enumerate(sources(game)):
    s=split(i);n=0
    try:
        for frames,times,fps in sample(entry,game,"motion"):
            m=[];global_=[];c=[]
            for j in range(1,len(frames)):
                dt=(times[j]-times[j-1])*1000
                if not 8<=dt<=65 or np.abs(frames[j].astype(np.int16)-frames[j-1]).mean()>42:
                    m=[];global_=[];c=[];continue
                v=g.observed(frames[j-1],frames[j])
                if v is not None:
                    a,b,d=v;m.append(a*3.125/dt);global_.append(b*3.125/dt);c.append(d)
            if len(m)>=12:
                r=g.features(np.asarray(m),np.asarray(global_),np.asarray(c))
                if r is not None and len(r[0]):data[s].append(r);n+=len(r[0])
        if n:manifest.append(dict(video=name,split=s,examples=n,fps=fps))
    except Exception as e:print("DECODE ERROR",name,repr(e),flush=True)
    (OUT/"manifest.json").write_text(json.dumps(manifest,indent=2))
    print(game,name,s,n,flush=True)
    if i>=17:break
if any(not a for a in data.values()):raise RuntimeError("Missing independent title-specific split; no substitutes")
D={s:tuple(np.concatenate([a[j] for a in items]).astype(np.float32) for j in range(4)) for s,items in data.items()}
x,y,b,p=D["train"]
old=torch.load("prior/motion_v4_candidate.pt",map_location="cpu",weights_only=False)
mean,std,scale=[np.asarray(old[k],np.float32) for k in ("mean","std","scale")]
assert len(mean)==22
model=nn.Sequential(nn.Linear(22,48),nn.SiLU(),nn.Dropout(.1),nn.Linear(48,48),nn.SiLU(),nn.Linear(48,6))
model.load_state_dict(old["state_dict"])
def rmse(a,b):return float(np.sqrt(np.mean((a-b)**2)))
def pred(s):
    x,y,b,p=D[s];model.eval()
    with torch.no_grad():z=torch.cat([model(q) for q in torch.from_numpy((x-mean)/std).split(8192)]).numpy()
    return p+z*scale
prior_val=rmse(pred("val"),D["val"][1]);prior_test=rmse(pred("test"),D["test"][1])
opt=torch.optim.AdamW(model.parameters(),lr=.0003,weight_decay=.005)
loader=DataLoader(TensorDataset(torch.from_numpy((x-mean)/std),torch.from_numpy((y-p)/scale)),batch_size=512,shuffle=True)
best=prior_val;state={k:v.clone() for k,v in model.state_dict().items()};ep=0
def save():
    torch.save(dict(state_dict=state,mean=mean,std=std,scale=scale,epoch=ep,validation_rmse=best),OUT/"best.pt")
save()
for epoch in range(24):
    model.train()
    for xx,yy in loader:
        opt.zero_grad(set_to_none=True);loss=(model(xx)-yy).square().mean();loss.backward()
        torch.nn.utils.clip_grad_norm_(model.parameters(),1.);opt.step()
    e=rmse(pred("val"),D["val"][1])
    if e<best*.999:
        best=e;ep=epoch+1;state={k:v.clone() for k,v in model.state_dict().items()};save()
    print(game,"epoch",epoch+1,"val",e,"best",best,flush=True)
    if epoch+1-ep>=8:break
model.load_state_dict(state);test=rmse(pred("test"),D["test"][1]);base=rmse(D["test"][2],D["test"][1])
m=dict(game=game,prior_test_rmse=prior_test,test_rmse=test,baseline_rmse=base,improvement_vs_prior_pct=100*(1-test/max(prior_test,1e-12)),improvement_vs_baseline_pct=100*(1-test/max(base,1e-12)),epoch=ep,parameters=sum(v.numel() for v in model.parameters()),videos={s:sum(a["split"]==s for a in manifest) for s in D},examples={s:len(a[0]) for s,a in D.items()},limits="Video-derived local flow proxy, not rendered frame quality, synchronized input or GPU latency. LoL source may be observer footage. Three recordings only if using OmniGame.")
(OUT/"metrics.json").write_text(json.dumps(m,indent=2));print(json.dumps(m,indent=2),flush=True)
