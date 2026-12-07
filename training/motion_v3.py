"""Longer temporal and spatial context for game motion, research only.
Preserve the exact original held-out windows and sample selection.
Select on validation only, report independent test once.
"""
import copy,json,os
from pathlib import Path
import numpy as np
import torch
from torch import nn
from torch.utils.data import TensorDataset,DataLoader
import gameplay_train as g
from gameplay_train import GAMES,fs,ROOT,windows,tarfile
OUT=Path("motion-v3-results");OUT.mkdir(exist_ok=True)
GAMES["train"]+=["diablo_iv","euro_truck_simulator_2","elden_ring","dave_the_diver","dark_souls_iii","baldurs_gate_3"]
# Eight historical observations. Keep early original samples by padding
# missing history with earliest available observations; never peek forward.
xy=np.array([(x/3,y/2) for y in range(3) for x in range(4)],np.float32)
neighbors=[[j for j in range(12) if abs(j%4-i%4)+abs(j//4-i//4)==1] for i in range(12)]
def features(m,glo,c):
    X=[];Y=[];B=[];P=[]
    for i in range(3,len(m)-3):
        hist=m[i-3:i+1]
        old=np.concatenate((hist.transpose(1,0,2).reshape(12,8),
          np.broadcast_to(glo[i-3:i+1].reshape(1,8),(12,8)),c[i-3:i+1].T,xy),axis=1)
        ids=np.maximum(np.arange(i-7,i-3),0)
        extra=np.concatenate((m[ids].transpose(1,0,2).reshape(12,8),
           np.broadcast_to(glo[ids].reshape(1,8),(12,8)),c[ids].T),axis=1)
        # Neighbor motion helps distinguish coherent scene motion from
        # independent local objects, including direction changes.
        neigh=np.array([hist[:,j].mean(1).reshape(-1) for j in neighbors],np.float32)
        spread=np.array([np.abs(hist[-1,j]-hist[-1,k]).mean(0) for k,j in enumerate(neighbors)],np.float32)
        feat=np.concatenate((old,extra,neigh,spread),axis=1)
        target=np.stack([m[i+1:i+1+h].sum(axis=0) for h in (1,2,3)],axis=1).reshape(12,6)
        v=np.clip(m[i]/8,-1,1);a=np.clip((v-m[i-1]/8)*.5,-.3,.3);hidden=np.zeros_like(v)
        cum=np.zeros_like(v);pred=[]
        for _ in (1,2,3):
            q=np.clip(1.18615961*v+.41741279*a-.04175667*hidden-.24872123*np.tanh(v)+.05128436*np.tanh(a),-1.5,1.5)
            cum+=8*.5*(v+q);a=np.clip(a+.3*(q-v)-.3*a,-.75,.75);hidden+=.35*(q-hidden);v=q;pred.append(cum.copy())
        base=np.stack(pred,axis=1).reshape(12,6)
        persist=np.concatenate([h*m[i] for h in (1,2,3)],axis=1)
        good=(np.max(np.abs(target),axis=1)<80)&(np.max(np.abs(old[:,:16]),axis=1)<80)
        X.append(feat[good]);Y.append(target[good]);B.append(base[good]);P.append(persist[good])
    if not X:return None
    return tuple(np.concatenate(z) for z in (X,Y,B,P))

def collect():
    splits={k:[] for k in GAMES}; manifest=[]
    for split,games in GAMES.items():
        for game in games:
            count=0
            limit=4 if split=="train" else 2
            try:
                shards=sorted(fs.glob(f"{ROOT}/{game}/shards/*.tar"))
                if not shards:raise RuntimeError("No shards listed")
                # Two independent videos per game, from different TARs if possible.
                for shard in shards[:limit]:
                    if count>=limit:break
                    with fs.open(shard,"rb",block_size=4*1024*1024) as f,tarfile.open(fileobj=f,mode="r:") as ar:
                        for mem in ar:
                            if not mem.isfile() or not mem.name.lower().endswith((".mp4",".mkv",".mov")):continue
                            n=0
                            for m,g,c,fps in windows(ar,mem):
                                z=features(m,g,c)
                                if z is not None and len(z[0]):
                                    splits[split].append(z);n+=len(z[0])
                            if n:
                                manifest.append(dict(split=split,game=game,shard=shard,member=mem.name,examples=n))
                                count+=1;print("DATA",manifest[-1],flush=True)
                            if count>=limit:break
            except Exception as e:
                print("DATA ERROR",game,repr(e),flush=True)
            (OUT/"manifest.json").write_text(json.dumps(manifest,indent=2))
    for split in GAMES:
        if len({x["game"] for x in manifest if x["split"]==split})<2:
            raise RuntimeError(f"Insufficient distinct games in {split}, not training or reporting a misleading result")
    return {k:tuple(np.concatenate([x[i] for x in v]).astype(np.float32) for i in range(4)) for k,v in splits.items()},manifest

def main():
    data,manifest=collect()
    previous=json.loads(Path("prior/manifest.json").read_text())
    key=lambda m:(m["game"],m["shard"],m["member"],m["examples"])
    for s in ("val","test"):
        assert sorted(key(m) for m in previous if m["split"]==s)==sorted(key(m) for m in manifest if m["split"]==s),"Held-out windows changed"
    old=torch.load("prior/gameplay_motion.pt",map_location="cpu",weights_only=False)
    dev=torch.device("cuda" if torch.cuda.is_available() else "cpu")
    teacher=nn.Sequential(nn.Linear(22,64),nn.SiLU(),nn.Linear(64,64),nn.SiLU(),nn.Linear(64,6))
    teacher.load_state_dict(old["state_dict"]);teacher.eval().to(dev)
    def teacher_pred(x,p):
        z=torch.from_numpy((x[:,:22]-old["mean"])/old["std"]).float()
        with torch.no_grad():a=torch.cat([teacher(q.to(dev)).cpu() for q in z.split(4096)]).numpy()
        return p+a*old["scale"]
    teacher_outputs={k:teacher_pred(v[0],v[3]) for k,v in data.items()}
    x,y,b,p=data["train"];vx,vy,vb,vp=data["val"];tx,ty,tb,tp=data["test"]
    mean=x.mean(0);std=np.maximum(x.std(0),.05);scale=np.maximum(y.std(0),.05)
    # Train a compact residual on the previous checkpoint. No change to
    # renderer or deployment; future inference cost needs measurement.
    model=nn.Sequential(nn.Linear(x.shape[1],64),nn.SiLU(),nn.Linear(64,48),nn.SiLU(),nn.Linear(48,6)).to(dev)
    with torch.no_grad():model[-1].weight.zero_();model[-1].bias.zero_()
    def norm(x):return torch.from_numpy(((x-mean)/std).astype(np.float32))
    ds=TensorDataset(norm(x),torch.from_numpy(((y-teacher_outputs["train"])/scale).astype(np.float32)))
    loader=DataLoader(ds,batch_size=1024,shuffle=True)
    opt=torch.optim.AdamW(model.parameters(),lr=.0006,weight_decay=.001)
    def predict(k):
        model.eval()
        with torch.no_grad():z=torch.cat([model(q.to(dev)).cpu() for q in norm(data[k][0]).split(4096)]).numpy()
        return teacher_outputs[k]+z*scale
    def rmse(a,b):return float(np.sqrt(np.mean((a-b)**2)))
    oldval=rmse(teacher_outputs["val"],vy);oldtest=rmse(teacher_outputs["test"],ty)
    # A zero-output correction reproduces the teacher; no degraded model
    # is selected merely because it has completed more epochs.
    best=oldval;state={k:v.detach().cpu().clone() for k,v in model.state_dict().items()};selected=0
    for epoch in range(40):
        model.train()
        for xx,yy in loader:
            xx,yy=xx.to(dev),yy.to(dev);opt.zero_grad(set_to_none=True)
            pred=model(xx);err=pred-yy
            # Combine RMSE-aligned objective with outlier resistance.
            loss=.5*err.square().mean()+.5*nn.functional.smooth_l1_loss(pred,yy,beta=.5)
            loss.backward();torch.nn.utils.clip_grad_norm_(model.parameters(),1.);opt.step()
        e=rmse(predict("val"),vy)
        if e<best*.999:
            best=e;selected=epoch+1;state={k:v.detach().cpu().clone() for k,v in model.state_dict().items()}
        if epoch in (19,29):
            for pg in opt.param_groups:pg["lr"]*=.5
        print("epoch",epoch+1,"validation",e,"selected",selected,flush=True)
    model.load_state_dict(state)
    pred=predict("test");test=rmse(pred,ty);base=rmse(tb,ty)
    metrics=dict(device=str(dev),examples={k:len(v[0]) for k,v in data.items()},
      games={k:sorted({m["game"] for m in manifest if m["split"]==k}) for k in data},
      history=8,features=x.shape[1],selected_epoch=selected,prior_validation_rmse=oldval,validation_rmse=best,
      prior_test_rmse=oldtest,test_rmse=test,recurrent_baseline_rmse=base,
      improvement_vs_prior_pct=100*(1-test/max(oldtest,1e-12)),improvement_vs_baseline_pct=100*(1-test/max(base,1e-12)),
      target_met=test<=base*.5,per_horizon_rmse=[rmse(pred[:,i:i+2],ty[:,i:i+2]) for i in (0,2,4)],
      parameters=sum(p.numel() for p in model.parameters()),
      limitations="Same normalized video optical-flow proxy, not actual frame distortion or NVOFA ground truth. No mouse actions or League footage verified. Teacher plus residual requires runtime benchmarking. No FG integration.")
    (OUT/"metrics.json").write_text(json.dumps(metrics,indent=2))
    torch.save(dict(state_dict=state,teacher=old,mean=mean,std=std,scale=scale,metrics=metrics),OUT/"motion_v3.pt")
    print(json.dumps(metrics,indent=2),flush=True)
if __name__=="__main__":main()
