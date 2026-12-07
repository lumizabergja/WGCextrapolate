"""Opt-in CPU adaptation worker for feature batches from completed REAL frames.
No screen capture, process injection, or GPU training. FG producer not yet connected.
The active runtime graph is immutable; candidates are staged for a session boundary."""
import argparse, copy, json, os, time
from pathlib import Path
import numpy as np, torch
from unified_fg import Unified,export,GAMES
torch.set_num_threads(1)
def load(path):
    m=Unified();m.load_state_dict(torch.load(path,map_location="cpu",weights_only=True));return m
def read(path):
    with np.load(path,allow_pickle=False) as z:
        game=int(z["game_id"]);session=str(z["session"].item());window=int(z["window"])
        if game not in range(3) or not session or window<0 or str(z["provenance"].item())!="completed_real_frames":raise ValueError("bad provenance")
        x,p,y,h,l=[np.asarray(z[k]) for k in ("motion_features","persistence","observed_future_motion","protection_features","protection_labels")]
        if x.ndim!=2 or x.shape[1]!=22 or p.shape!=(len(x),6) or y.shape!=p.shape or h.ndim!=2 or h.shape[1]!=20 or l.shape!=(len(h),):raise ValueError("shape mismatch")
        if len(x)>4096 or len(h)>8192 or not all(np.isfinite(a).all() for a in (x,p,y,h,l)) or not np.isin(l,[-1,0,1,2]).all():raise ValueError("invalid batch")
        # -1 means unknown. No pseudo-labels from the model's own predictions.
        return game,session,window,tuple(torch.from_numpy(a.astype(np.float32)) for a in (x,p,y,h))+ (torch.from_numpy(l.astype(np.int64)),)
def merge(items):
    return tuple(torch.cat([q[i] for q in items],0) for i in range(5))
def evaluate(m,a,game):
    x,p,y,h,l=a;g=torch.tensor([game]);m.eval()
    with torch.no_grad():
        pred,prob,mask=m(x,p,h,g);loss=float((pred-y).square().mean()) if len(x) else None
        known=l>=0;true=l>0
        tp=int((mask&true&known).sum());fp=int((mask&~true&known).sum());fn=int((~mask&true&known).sum())
        f2=5*tp/max(5*tp+4*fn+fp,1)
        return dict(mse=loss,f2=f2,tp=tp,fp=fp,fn=fn,known=int(known.sum()),recall=tp/max(tp+fn,1),precision=tp/max(tp+fp,1))
def fit(active,train,val,game):
    candidate=copy.deepcopy(active);g=torch.tensor([game]);x,p,y,h,l=train
    if len(x)>=96 and len(val[0])>=96:
        opt=torch.optim.Adam(candidate.motion.parameters(),lr=1e-4)
        for _ in range(4):
            for ids in torch.randperm(len(x)).split(256):
                opt.zero_grad(set_to_none=True)
                q=p[ids]+candidate.motion((x[ids]-candidate.mean[game])/candidate.std[game],g)*candidate.scale[game]
                loss=(q-y[ids]).square().mean();loss.backward();torch.nn.utils.clip_grad_norm_(candidate.motion.parameters(),.5);opt.step()
    # Only learn protection from explicitly labeled pixels, e.g. exact
    # synthetic overlays constructed from real frames or reviewed masks.
    valid=(l>=0).nonzero().flatten()
    vl=val[-1]
    enough=all(int((l==i).sum())>=32 and int((vl==i).sum())>=16 for i in range(3))
    if enough:
        opt=torch.optim.Adam(candidate.protection.parameters(),lr=1e-4)
        for _ in range(4):
            for ids in valid[torch.randperm(len(valid))].split(512):
                opt.zero_grad(set_to_none=True);loss=torch.nn.functional.cross_entropy(candidate.protection(h[ids],g),l[ids]);loss.backward();torch.nn.utils.clip_grad_norm_(candidate.protection.parameters(),.5);opt.step()
    before=evaluate(active,val,game);after=evaluate(candidate,val,game)
    motion_ok=before["mse"] is not None and after["mse"]<before["mse"]*.995
    protect_ok=enough and after["f2"]>before["f2"]+.002 and after["recall"]>=before["recall"]-.005 and after["precision"]>=before["precision"]-.005
    if not motion_ok:candidate.motion.load_state_dict(active.motion.state_dict())
    if not protect_ok:candidate.protection.load_state_dict(active.protection.state_dict())
    return candidate,dict(game=GAMES[game],motion_accepted=bool(motion_ok),protection_accepted=bool(protect_ok),before=before,after=evaluate(candidate,val,game))
def process(active_path,inbox,stage):
    # Separate recording windows; validation windows always later than fitting.
    paths=sorted(inbox.glob("*.npz"),key=lambda q:q.stat().st_mtime)
    if len(paths)<6:return None
    items=[]
    for p in paths[:32]:
        try:items.append((p,read(p)))
        except Exception as e:print("Rejected",p.name,str(e),flush=True);p.unlink(missing_ok=True)
    active=load(active_path);report=[]
    for game in range(3):
        q=[(p,s,w,a) for p,(g,s,w,a) in items if g==game]
        if len(q)<6:continue
        # One session at a time, disjoint windows with a gap. Producer must
        # guarantee each sample uses only its window's real observations.
        session=q[-1][1];q=[v for v in q if v[1]==session];wins=sorted({v[2] for v in q})
        if len(wins)<5:continue
        cut=wins[-2];train=[a for p,s,w,a in q if w<cut-1];val=[a for p,s,w,a in q if w>=cut]
        if not train or not val:continue
        active,m=fit(active,merge(train),merge(val),game);report.append(m)
        for p,s,w,a in q:p.unlink(missing_ok=True)
    if not report:return None
    if any(r["motion_accepted"] or r["protection_accepted"] for r in report):
        stage.mkdir(exist_ok=True,parents=True)
        # Publish a complete versioned directory with a single atomic pointer.
        version=str(time.time_ns());tmp=stage/(version+".tmp");tmp.mkdir()
        torch.save(active.state_dict(),tmp/"unified.pt");export(active,tmp/"unified.onnx")
        import onnx
        onnx.checker.check_model(onnx.load(str(tmp/"unified.onnx")))
        (tmp/"report.json").write_text(json.dumps(report,indent=2))
        tmp.rename(stage/version)
        pointer=stage/"candidate.tmp";pointer.write_text(version);os.replace(pointer,stage/"candidate.txt")
    return report
if __name__=="__main__":
    ap=argparse.ArgumentParser();ap.add_argument("--active",type=Path,required=True);ap.add_argument("--inbox",type=Path,required=True);ap.add_argument("--stage",type=Path,required=True);ap.add_argument("--watch",action="store_true");a=ap.parse_args()
    a.inbox.mkdir(exist_ok=True,parents=True)
    if os.name=="nt":
        import ctypes
        ctypes.windll.kernel32.SetPriorityClass(ctypes.windll.kernel32.GetCurrentProcess(),0x40) # idle priority
    else:
        try:os.nice(15)
        except OSError:pass
    while True:
        r=process(a.active,a.inbox,a.stage)
        if r is not None:print(json.dumps(r,indent=2),flush=True)
        if not a.watch:break
        time.sleep(10)
