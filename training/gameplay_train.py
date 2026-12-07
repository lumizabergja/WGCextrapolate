"""Training-only research experiment. No FG compilation or deployment.
Uses seekable HTTP ranges to decode bounded windows of public Lumine2 video TARs.
Targets are image-derived backward optical flow, not engine truth or mouse labels.
"""
import os, json, math, random, time, traceback, tarfile
from pathlib import Path
import av, cv2, numpy as np, torch
from torch import nn
from huggingface_hub import HfFileSystem
from torch.utils.data import DataLoader, TensorDataset

SEED=20261207
random.seed(SEED); np.random.seed(SEED); torch.manual_seed(SEED)
torch.set_num_threads(min(4,os.cpu_count() or 1)); cv2.setNumThreads(1)
ROOT="datasets/LumineResearch/Lumine2-data"
GAMES={
 "train":["counter_strike_2","battlefield_4","atomic_heart","call_of_duty_modern_warfare","cyberpunk2077","deep_rock_galactic","dying_light_2_stay_human_reloaded_edition","borderlands_4"],
 "val":["call_of_duty_black_ops_iii","far_cry_primal"],
 "test":["escape_from_tarkov","call_of_duty_modern_warfare_ii"],
}
OUT=Path("training-results");OUT.mkdir(exist_ok=True)
fs=HfFileSystem()
rng=np.random.default_rng(SEED)
W,H=320,180
FRAMES=180
HISTORY=4
HORIZONS=(1,2,3)
SCALE=np.array([1920/W,1080/H],dtype=np.float32)
flow=cv2.DISOpticalFlow_create(cv2.DISOPTICAL_FLOW_PRESET_FAST)
flow.setUseSpatialPropagation(True)

def observed(prev,cur):
    # Current -> previous; match the sign of FG's backward flow.
    f=flow.calc(cur,prev,None)
    if f is None or not np.isfinite(f).all():return None
    g=np.median(f.reshape(-1,2),axis=0)*SCALE
    tiles=[]; confidence=[]
    for y in range(3):
        for x in range(4):
            a=f[y*60:(y+1)*60,x*80:(x+1)*80].reshape(-1,2)
            m=np.median(a,axis=0)
            tiles.append(m*SCALE-g)
            confidence.append(float(np.mean(np.linalg.norm((a-m)*SCALE,axis=1)<4.0)))
    return np.asarray(tiles,np.float32),g.astype(np.float32),np.asarray(confidence,np.float32)

def windows(archive,member):
    # TAR extraction is seekable; PyAV seeks only to requested windows.
    entry=archive.extractfile(member)
    if entry is None:return
    with av.open(entry,mode="r",format=None) as video:
        st=video.streams.video[0];st.thread_type="AUTO"
        fps=float(st.average_rate or 60)
        if not 45<=fps<=75: return
        duration=float(st.duration*st.time_base) if st.duration else float(video.duration or 0)/1e6
        positions=[max(0,min(duration-4,duration*q)) for q in (.17,.58)] if duration>8 else [0]
        for pos in positions:
            if pos>0:
                video.seek(int(pos/st.time_base),stream=st,backward=True,any_frame=False)
            old=None;oldtime=None;motions=[];globals_=[];confs=[]
            for fr in video.decode(st):
                if fr.pts is None:continue
                ts=float(fr.pts*st.time_base)
                if ts<pos:continue
                im=fr.reformat(width=W,height=H,format="gray").to_ndarray()
                if old is not None:
                    dt=(ts-oldtime)*1000
                    cut=float(np.abs(im.astype(np.int16)-old.astype(np.int16)).mean())>42
                    if cut or not 8<=dt<=35:
                        motions=[];globals_=[];confs=[]
                    else:
                        z=observed(old,im)
                        if z is not None:
                            t,g,c=z
                            # Normalize to pixels / 3.125ms, equivalent to
                            # the runtime's velocity normalization before /8.
                            motions.append(t*(3.125/dt))
                            globals_.append(g*(3.125/dt));confs.append(c)
                old=im;oldtime=ts
                if len(motions)>=FRAMES-1:break
                if ts>pos+8:break
            if len(motions)>=40:
                yield np.asarray(motions),np.asarray(globals_),np.asarray(confs),fps

def features(m,g,c):
    # History through current anchor only. No future inputs.
    X=[];Y=[];B=[];P=[]
    for i in range(HISTORY-1,len(m)-max(HORIZONS)):
        history=m[i-HISTORY+1:i+1]
        # 4 past local vectors + 4 past global vectors + confidence + tile coords
        xy=np.array([(x/3,y/2) for y in range(3) for x in range(4)],np.float32)
        feat=np.concatenate((history.transpose(1,0,2).reshape(12,-1),
             np.broadcast_to(g[i-HISTORY+1:i+1].reshape(1,-1),(12,8)),
             c[i-HISTORY+1:i+1].T,xy),axis=1)
        target=np.stack([m[i+1:i+1+h].sum(axis=0) for h in HORIZONS],axis=1).reshape(12,6)
        # Fixed previous recurrent readout, zero unknown future actions.
        # Baseline evaluated on same normalized motion target; no claim of
        # exact runtime elapsed-time rollout or rendered-frame quality.
        v=np.clip(m[i]/8,-1,1);a=np.clip((v-m[i-1]/8)*.5,-.3,.3);hidden=np.zeros_like(v)
        cumulative=np.zeros_like(v);pred=[]
        for _ in HORIZONS:
            q=np.clip(1.18615961*v+.41741279*a-.04175667*hidden-.24872123*np.tanh(v)+.05128436*np.tanh(a),-1.5,1.5)
            cumulative+=8*.5*(v+q)
            a=np.clip(a+.3*(q-v)-.3*a,-.75,.75);hidden+=.35*(q-hidden);v=q
            pred.append(cumulative.copy())
        base=np.stack(pred,axis=1).reshape(12,6)
        persist=np.concatenate([h*m[i] for h in HORIZONS],axis=1)
        # Retain motion boundaries, but reject unreliable gross optical-flow
        # outliers; report this selection in metrics.
        good=(np.max(np.abs(target),axis=1)<80)&(np.max(np.abs(feat[:,:16]),axis=1)<80)
        X.append(feat[good]);Y.append(target[good]);B.append(base[good]);P.append(persist[good])
    if not X:return None
    return tuple(np.concatenate(z) for z in (X,Y,B,P))

def collect():
    splits={k:[] for k in GAMES}; manifest=[]
    for split,games in GAMES.items():
        for game in games:
            count=0
            try:
                shards=sorted(fs.glob(f"{ROOT}/{game}/shards/*.tar"))
                if not shards:raise RuntimeError("No shards listed")
                # Two independent videos per game, from different TARs if possible.
                for shard in shards[:2]:
                    if count>=2:break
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
                            if count>=2:break
            except Exception as e:
                print("DATA ERROR",game,repr(e),flush=True)
            (OUT/"manifest.json").write_text(json.dumps(manifest,indent=2))
    for split in GAMES:
        if len({x["game"] for x in manifest if x["split"]==split})<2:
            raise RuntimeError(f"Insufficient distinct games in {split}, not training or reporting a misleading result")
    return {k:tuple(np.concatenate([x[i] for x in v]).astype(np.float32) for i in range(4)) for k,v in splits.items()},manifest

def train(data,manifest):
    x,y,b,p=data["train"]
    mean=x.mean(0);std=np.maximum(x.std(0),.05)
    scale=np.maximum(y.std(0),.05)
    # Small residual model; predict correction to persistence, not full RGB.
    model=nn.Sequential(nn.Linear(x.shape[1],64),nn.SiLU(),nn.Linear(64,64),nn.SiLU(),nn.Linear(64,6))
    with torch.no_grad():model[-1].weight.zero_();model[-1].bias.zero_()
    dev=torch.device("cuda" if torch.cuda.is_available() else "cpu");model.to(dev)
    X=torch.from_numpy((x-mean)/std);Y=torch.from_numpy((y-p)/scale)
    loader=DataLoader(TensorDataset(X,Y),batch_size=512,shuffle=True)
    opt=torch.optim.AdamW(model.parameters(),lr=.001,weight_decay=.0001)
    vx,vy,vb,vp=data["val"]
    tx,ty,tb,tp=data["test"]
    def predict(a,p):
        model.eval()
        with torch.no_grad():
            z=torch.cat([model(q.to(dev)).cpu() for q in torch.from_numpy((a-mean)/std).split(4096)]).numpy()
        return p+z*scale
    def rmse(a,b):return float(np.sqrt(np.mean((a-b)**2)))
    best=float("inf");state=None;best_epoch=0
    for epoch in range(25):
        model.train()
        for xx,yy in loader:
            xx,yy=xx.to(dev),yy.to(dev)
            opt.zero_grad(set_to_none=True)
            loss=nn.functional.smooth_l1_loss(model(xx),yy,beta=.3)
            loss.backward();torch.nn.utils.clip_grad_norm_(model.parameters(),1.)
            opt.step()
        e=rmse(predict(vx,vp),vy)
        if e<best:
            best=e;best_epoch=epoch+1;state={k:v.detach().cpu().clone() for k,v in model.state_dict().items()}
        print("epoch",epoch+1,"validation",e,flush=True)
    model.load_state_dict(state)
    pred=predict(tx,tp)
    r=rmse(pred,ty);baseline=rmse(tb,ty);persist=rmse(tp,ty)
    result=dict(dataset="LumineResearch/Lumine2-data",device=str(dev),examples={k:len(v[0]) for k,v in data.items()},
      games={k:sorted({x["game"] for x in manifest if x["split"]==k}) for k in GAMES},best_epoch=best_epoch,
      validation_rmse=best,test_rmse=r,baseline_rmse=baseline,persistence_rmse=persist,
      improvement_pct=100*(1-r/max(baseline,1e-12)),target_met=r<=baseline*.5,
      unit="sum of normalized backward-flow pixels/3.125ms across 1-3 observed frame intervals; not RGB error",
      limitations="DIS flow at 320x180 scaled to 1080p, not NVOFA or engine truth; video only, no synchronized action features yet; game-level holdout; no FG compilation or integration.")
    (OUT/"metrics.json").write_text(json.dumps(result,indent=2))
    torch.save({"state_dict":state,"mean":mean,"std":std,"scale":scale,"metrics":result},OUT/"gameplay_motion.pt")
    print(json.dumps(result,indent=2),flush=True)

if __name__=="__main__":
    try:
        data,manifest=collect()
        train(data,manifest)
    except Exception:
        (OUT/"error.txt").write_text(traceback.format_exc())
        raise
