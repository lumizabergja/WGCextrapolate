"""Distill the six completed teachers into one shared native-input student.
DIS optical flow is a CPU training proxy for hardware NVOFA, not the same field.
Exact synthetic mask labels complement teacher probabilities. No app deployment.
"""
import json,os,cv2,numpy as np,torch
from pathlib import Path
from torch import nn
from torch.utils.data import DataLoader,TensorDataset
from runtime_student import Student,motion_rows,protection_rows,confidence
from unified_fg import Unified
import student_teacher_features as t
import student_motion_features as m
from focused_sources import sources,sample
from native_copy_contract import native_composite,union_mask
torch.manual_seed(81);torch.set_num_threads(4);cv2.setNumThreads(1)
rng=np.random.default_rng(81)
OUT=Path("native-all-student-results");OUT.mkdir(exist_ok=True)
teacher=Unified();teacher.load_state_dict(torch.load("teacher/unified.pt",map_location="cpu",weights_only=True));teacher.eval()
data={s:{k:[] for k in ("motion","hud")} for s in ("train","val","test")}
manifest=[]
@torch.no_grad()
def motion_samples(x,y,base,p,game,s,aspect=False):
    for g in (0,game):
        v=torch.from_numpy(x);pr=teacher.motion((v-teacher.mean[g])/teacher.std[g],torch.tensor([g]))*teacher.scale[g]
        rows=motion_rows(x,g);rows[:,27]=float(aspect)
        data[s]["motion"].append((rows,((y-p)/16).astype(np.float32),pr.numpy()/16,p,y))
def clip(im,kind):
    H,W=t.H,t.W;ih,iw=im.shape[:2]
    if ih<H+32 or iw<W+32:return None
    if kind==1 and t.game=="cs2":
        x=int(np.clip(iw//2-W//2+rng.integers(-8,9),16,iw-W-16));y=int(np.clip(ih//2-H//2+rng.integers(-8,9),16,ih-H-16))
    else:x=int(rng.integers(16,iw-W-15));y=int(rng.integers(16,ih-H-15))
    rgb,alpha=t.overlay(kind);a=alpha[...,None]/255.;frames=[]
    pos=np.zeros(2,dtype=int);static=rng.random()<.2
    for j in range(5):
        if not static:pos=np.clip(pos+rng.integers(-5,6,2),-12,12)
        dx,dy=pos
        bg=im[y+dy:y+dy+H,x+dx:x+dx+W].astype(np.float32)
        f=np.rint(np.clip(bg*(1-a)+rgb*a+rng.uniform(-1.5,1.5),0,255)).astype(np.uint8)
        if rng.random()<.2:
            ok,z=cv2.imencode(".jpg",f,[int(cv2.IMWRITE_JPEG_QUALITY),int(rng.integers(75,101))])
            if ok:f=cv2.imdecode(z,cv2.IMREAD_COLOR)
        frames.append(f)
    fr=np.stack(frames)
    gray=np.rint(fr[...,0]*.0722+fr[...,1]*.7152+fr[...,2]*.2126).astype(np.uint8)
    flow=m.flow.calc(gray[-1],gray[-2],None)
    if flow is None or not np.isfinite(flow).all():return None
    g=gray.astype(np.float32)/255;prior=np.zeros((H,W),np.float32)
    for j in range(1,4):prior=confidence(g[j-1],g[j],prior)
    # Runtime R8 prior is quantized once per real pair.
    prior=np.rint(prior*255)/255
    xstudent=protection_rows(g,flow,prior,(x,y),(iw,ih)).reshape(-1,32)
    xteacher=t.features(fr).reshape(-1,20)
    lab=np.where(alpha.ravel()>0,kind,0).astype(np.int64)
    return xstudent,xteacher,lab
@torch.no_grad()
def hud_samples(im,kind,game,s,aspect=False):
    z=clip(im,kind)
    if z is None:return 0
    x,xt,y=z
    if s=="train":
        pos=np.flatnonzero(y>0);neg=np.flatnonzero(y==0)
        ids=np.concatenate([rng.choice(pos,min(len(pos),384),False),rng.choice(neg,min(len(neg),1536),False)])
    else:ids=rng.choice(len(y),4096,False)
    for g in (0,game):
        q=x[ids].copy();q[:,24+g]=1;q[:,27]=float(aspect)
        soft=teacher.protection(torch.from_numpy(xt[ids]),torch.tensor([g])).softmax(-1).numpy()
        data[s]["hud"].append((q,y[ids],soft))
    return len(ids)
def split(i):return "val" if i%5==0 else "test" if i%5==1 else "train"
for game,g in (("cs2",1),("lol",2)):
    t.game=game
    # Separate passes so each archive reader is closed before re-opening.
    for kind in ("motion","protection"):
        for i,(name,entry) in enumerate(sources(game)):
            s=split(i);n=0
            try:
                for frames,times,fps in sample(entry,game,kind):
                    if kind=="motion":
                        aspect=game=="cs2" and rng.random()<.65
                        if aspect:
                            frames=[cv2.resize(f[:,40:280],(320,180),interpolation=cv2.INTER_LINEAR) for f in frames]
                        a,b,c=[],[],[]
                        for j in range(1,len(frames)):
                            dt=1000*(times[j]-times[j-1])
                            if not 8<=dt<=65 or np.abs(frames[j].astype(np.int16)-frames[j-1]).mean()>42:
                                a,b,c=[],[],[];continue
                            v=m.observed(frames[j-1],frames[j])
                            if v is not None:
                                x,y,z=v;a.append(x*3.125/dt);b.append(y*3.125/dt);c.append(z)
                        if len(a)>=12:
                            z=m.features(np.asarray(a),np.asarray(b),np.asarray(c))
                            if z is not None and len(z[0]):motion_samples(*z,g,s,aspect);n+=len(z[0])
                    else:
                        for _ in range(3):
                            im=frames[0];aspect=game=="cs2" and rng.random()<.65
                            if aspect:
                                h,w=im.shape[:2];cw=min(w,int(h*4/3));ch=min(h,int(w*3/4));cx=(w-cw)//2;cy=(h-ch)//2
                                dst=(1280,960) if rng.random()<.5 else (1440,1080)
                                im=cv2.resize(im[cy:cy+ch,cx:cx+cw],dst,interpolation=cv2.INTER_LINEAR)
                            for k in (0,1,2):n+=hud_samples(im,k,g,s,aspect)
            except Exception as e:print("source error",game,kind,name,repr(e),flush=True)
            manifest.append(dict(game=game,task=kind,video=name,split=s,examples=n))
            (OUT/"manifest.json").write_text(json.dumps(manifest,indent=2))
            print(game,kind,name,s,n,flush=True)
            if i>=17:break
D={}
for s,items in data.items():
    D[s]={}
    for k,rows in items.items():
        if not rows:raise RuntimeError("Missing "+s+" "+k)
        D[s][k]=tuple(np.concatenate([a[j] for a in rows]) for j in range(len(rows[0])))
        for g in range(3):
            z=D[s][k][0][:,24+g]>0
            assert z.sum()>=100,(s,k,g)
            if k=="hud":assert np.bincount(D[s][k][1][z],minlength=3).min()>=10,(s,k,g,"classes")
# Two reserved logits become independent hand and gun heads.
for split in D:
    files=sorted(Path("viewmodel-native").glob(split+"-*.npz"))
    if not files:raise RuntimeError("Missing viewmodel split "+split)
    rows=[]
    for path in files:
        with np.load(path,allow_pickle=False) as z:rows.append((z["x"],z["y"]))
    D[split]["viewmodel"]=tuple(np.concatenate([a[j] for a in rows]) for j in range(2))
    labels=D[split]["viewmodel"][1]
    for i in range(2):
        if min(int((labels[:,i]==1).sum()),int((labels[:,i]==0).sum()))<100:raise RuntimeError("Missing viewmodel classes")
model=Student();opt=torch.optim.AdamW(model.parameters(),lr=.001,weight_decay=.0001)
def predict(x):
    model.eval()
    with torch.no_grad():return torch.cat([model(q) for q in torch.from_numpy(x).split(8192)]).numpy()
def metrics(s,thresholds=None):
    x,y,z,p,truth=D[s]["motion"];pred=p+predict(x)[:,:6]*16
    hx,hy,soft=D[s]["hud"];logits=predict(hx)[:,6:9]
    prob=np.exp(logits-logits.max(1,keepdims=True));prob/=prob.sum(1,keepdims=True)
    report={};ths=[];objectives=[]
    for g,game in enumerate(("universal","cs2","lol")):
        mask=x[:,24+g]>0;hmask=hx[:,24+g]>0
        y1=hy[hmask];p1=prob[hmask];soft1=soft[hmask];truth1=y1>0
        def evaluate(q,t):
            detected=q[:,1:].max(1)>=t;tp=int((detected&truth1).sum());fp=int((detected&~truth1).sum());fn=int((~detected&truth1).sum())
            return dict(recall=tp/max(tp+fn,1),precision=tp/max(tp+fp,1),reticle_recall=float(detected[y1==1].mean()),hud_recall=float(detected[y1==2].mean()),false_background_rate=fp/max(int((~truth1).sum()),1),f2=5*tp/max(5*tp+4*fn+fp,1))
        def objective(q):return q["f2"]+.2*min(q["reticle_recall"],q["hud_recall"])
        th=float(thresholds[g]) if thresholds is not None else float(max(np.linspace(.1,.95,35),key=lambda a:objective(evaluate(p1,a))))
        mt=evaluate(p1,th);teacher_h=evaluate(soft1,float(teacher.threshold[g]))
        rmse=lambda a:float(np.sqrt(np.mean((a-truth[mask])**2)))
        base=rmse(p[mask]);st=rmse(pred[mask]);te=rmse((p+z*16)[mask])
        report[game]=dict(student_motion_rmse=st,teacher_motion_rmse=te,persistence_motion_rmse=base,student_mask=mt,teacher_mask=teacher_h,threshold=th)
        ths.append(th);objectives.append(objective(mt)-.35*st/max(base,.001))
    vx,vy=D[s]["viewmodel"];vp=1/(1+np.exp(-np.clip(predict(vx)[:,9:11],-40,40)))
    vm={}
    for k,name in enumerate(("hands_forearms","gun")):
        known=vy[:,k]>=0;y=vy[known,k]>0;q=vp[known,k]
        def ev(t):
            z=q>=t;tp=int((z&y).sum());fp=int((z&~y).sum());fn=int((~z&y).sum())
            return dict(recall=tp/max(tp+fn,1),precision=tp/max(tp+fp,1),iou=tp/max(tp+fp+fn,1),f2=5*tp/max(5*tp+4*fn+fp,1))
        th=float(thresholds[3+k]) if thresholds is not None else float(max(np.linspace(.1,.9,33),key=lambda t:ev(t)["f2"]))
        vm[name]=dict(threshold=th,**ev(th));ths.append(th)
        objectives.append(vm[name]["f2"])
    report["cs2_viewmodel"]=vm
    return float(np.mean(objectives)),ths,report
loaders={}
for k,rows in D["train"].items():
    cols=rows[:3] if k!="viewmodel" else (*rows,np.zeros((len(rows[0]),1),np.float32))
    loaders[k]=DataLoader(TensorDataset(*[torch.from_numpy(a) for a in cols]),batch_size=2048,shuffle=True)
best=-float("inf");state=None;selected=0;thresholds=None
for epoch in range(30):
    model.train();iters={k:iter(v) for k,v in loaders.items()}
    for step in range(max(len(v) for v in loaders.values())):
        losses=[]
        for k in ("motion","hud","viewmodel"):
            try:x,y,z=next(iters[k])
            except StopIteration:iters[k]=iter(loaders[k]);x,y,z=next(iters[k])
            q=model(x)
            if k=="motion":
                losses.append(8*(.6*nn.functional.smooth_l1_loss(q[:,:6],y)+.4*nn.functional.smooth_l1_loss(q[:,:6],z)))
            elif k=="viewmodel":
                known=y>=0
                if known.any():losses.append(.7*nn.functional.binary_cross_entropy_with_logits(q[:,9:11][known],y[known],pos_weight=torch.tensor(2.)))
            else:
                logits=q[:,6:9]
                losses.append(.7*nn.functional.cross_entropy(logits,y,weight=torch.tensor([1.,3.,3.]))+.3*nn.functional.kl_div(logits.log_softmax(-1),z,reduction="batchmean"))
        opt.zero_grad(set_to_none=True);sum(losses).backward();nn.utils.clip_grad_norm_(model.parameters(),1.);opt.step()
    score,th,report=metrics("val")
    if score>best+1e-5:
        best=score;selected=epoch+1;thresholds=th;state={k:v.clone() for k,v in model.state_dict().items()}
        torch.save(dict(state_dict=state,thresholds=thresholds,epoch=selected),OUT/"best.pt")
    print("epoch",epoch+1,"validation_score",score,"selected",selected,json.dumps(report),flush=True)
    if epoch+1-selected>=7:break
model.load_state_dict(state);_,_,result=metrics("test",thresholds)
model.eval()
x=torch.randn(128,32)
torch.onnx.export(model,x,str(OUT/"runtime-student-fp32.onnx"),opset_version=17,dynamo=False,input_names=["rows"],output_names=["outputs"],dynamic_axes={"rows":{0:"rows"},"outputs":{0:"rows"}})
half=Student().half().eval();half.load_state_dict(state)
torch.onnx.export(half,x.half(),str(OUT/"runtime-student-fp16.onnx"),opset_version=17,dynamo=False,input_names=["rows"],output_names=["outputs"],dynamic_axes={"rows":{0:"rows"},"outputs":{0:"rows"}})
import onnx,onnxruntime as ort
for p in OUT.glob("*.onnx"):onnx.checker.check_model(onnx.load(str(p)))
session=ort.InferenceSession(str(OUT/"runtime-student-fp32.onnx"),providers=["CPUExecutionProvider"])
with torch.no_grad():
    ref=model(x).numpy();actual=session.run(None,{"rows":x.numpy()})[0];np.testing.assert_allclose(ref,actual,atol=1e-5,rtol=1e-5)
    halferr=float(np.max(np.abs(half(x.half()).float().numpy()-ref)))
report=dict(native_copy="hard mask union; exact source copy when mask correct; no reconstruction of protected pixels",aspect_augmentation="center-crop/resize approximation of 4:3, not engine-native footage",parameters=sum(p.numel() for p in model.parameters()),architecture="shared 32->16->16, FP16-aligned",best_epoch=selected,test=result,fp16_cpu_rounding_max_error=halferr,gpu_verified=False,fg_integrated=False,limits="DIS video motion proxy rather than NVOFA; synthetic mask labels on game footage, some original HUD unlabeled, reused teacher recordings. LoL only three videos. Runtime feature parity and GPU execution untested; no native 1ms benchmark.")
(OUT/"metrics.json").write_text(json.dumps(report,indent=2));print(json.dumps(report,indent=2),flush=True)
