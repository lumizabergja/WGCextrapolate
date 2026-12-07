"""Single-network motion V4 research. No renderer changes."""
import json, numpy as np, torch
from pathlib import Path
from torch import nn
from torch.utils.data import DataLoader, TensorDataset
import motion_v3 as v3
OUT=Path("motion-v4-results");OUT.mkdir(exist_ok=True)
v3.OUT=OUT
torch.set_num_threads(4)
def rmse(a,b):return float(np.sqrt(np.mean((a-b)**2)))
data,manifest=v3.collect()
prev=json.loads(Path("prior/manifest.json").read_text())
key=lambda m:(m["game"],m["shard"],m["member"],m["examples"])
for s in ("val","test"):
    assert sorted(key(m) for m in prev if m["split"]==s)==sorted(key(m) for m in manifest if m["split"]==s)
old=torch.load("prior/gameplay_motion.pt",map_location="cpu",weights_only=False)
teacher=nn.Sequential(nn.Linear(22,64),nn.SiLU(),nn.Linear(64,64),nn.SiLU(),nn.Linear(64,6))
teacher.load_state_dict(old["state_dict"]);teacher.eval()
def oldpred(x,p):
    with torch.no_grad():return p+teacher(torch.from_numpy((x[:,:22]-old["mean"])/old["std"]).float()).numpy()*old["scale"]
reference={k:oldpred(d[0],d[3]) for k,d in data.items()}
x,y,b,p=data["train"];vx,vy,vb,vp=data["val"];tx,ty,tb,tp=data["test"]
mean=x.mean(0);std=np.maximum(x.std(0),.05);scale=np.maximum(y.std(0),.05)
def norm(x,n):return torch.from_numpy(((x[:,:n]-mean[:n])/std[:n]).astype(np.float32))
baseval=rmse(reference["val"],vy)
best=baseval;chosen=None
for n,width,seed,mix in [(22,48,11,.15),(x.shape[1],32,12,.35),(x.shape[1],48,13,.15),(x.shape[1],48,14,.5)]:
    torch.manual_seed(seed)
    model=nn.Sequential(nn.Linear(n,width),nn.SiLU(),nn.Dropout(.1),nn.Linear(width,width),nn.SiLU(),nn.Linear(width,6))
    opt=torch.optim.AdamW(model.parameters(),lr=.001,weight_decay=.01)
    scheduler=torch.optim.lr_scheduler.CosineAnnealingLR(opt,T_max=20,eta_min=.0001)
    target=((1-mix)*(y-p)+mix*(reference["train"]-p))/scale
    loader=DataLoader(TensorDataset(norm(x,n),torch.from_numpy(target.astype(np.float32))),batch_size=1024,shuffle=True)
    for epoch in range(20):
        model.train()
        for xx,yy in loader:
            opt.zero_grad(set_to_none=True)
            loss=(model(xx)-yy).square().mean()
            loss.backward();torch.nn.utils.clip_grad_norm_(model.parameters(),1.);opt.step()
        scheduler.step();model.eval()
        with torch.no_grad():val=rmse(vp+model(norm(vx,n)).numpy()*scale,vy)
        if val<best*.999:
            best=val;chosen=(n,width,seed,epoch+1,{k:v.clone() for k,v in model.state_dict().items()})
        print("candidate",n,width,seed,"epoch",epoch+1,"validation",val,"best",best,flush=True)
if chosen:
    n,width,seed,ep,state=chosen
    model=nn.Sequential(nn.Linear(n,width),nn.SiLU(),nn.Dropout(.1),nn.Linear(width,width),nn.SiLU(),nn.Linear(width,6))
    model.load_state_dict(state);model.eval()
    with torch.no_grad():pred=tp+model(norm(tx,n)).numpy()*scale
    params=sum(v.numel() for v in model.parameters())
else:
    pred=reference["test"];n=22;width=64;ep=0;params=sum(v.numel() for v in teacher.parameters())
test=rmse(pred,ty);prior_test=rmse(reference["test"],ty);baseline=rmse(tb,ty)
metrics=dict(validation_rmse=best,prior_validation_rmse=baseval,test_rmse=test,prior_test_rmse=prior_test,baseline_rmse=baseline,improvement_vs_prior_pct=100*(1-test/prior_test),improvement_vs_baseline_pct=100*(1-test/baseline),target_met=test<=baseline*.5,beats_prior=test<prior_test,selected_epoch=ep,features=n,parameters=params,heldout_previously_used=True,gpu_latency_verified=False,limitations="Video-derived flow proxy; reused benchmark, not fresh independent confirmation. No actual NVOFA, synchronized inputs, RGB quality, or GPU timing. No FG integration.")
if chosen:
    torch.save(dict(state_dict=state,mean=mean[:n],std=std[:n],scale=scale,metrics=metrics),OUT/"motion_v4_candidate.pt")
(OUT/"metrics.json").write_text(json.dumps(metrics,indent=2))
print(json.dumps(metrics,indent=2),flush=True)
