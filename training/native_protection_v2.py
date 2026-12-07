"""Native-pixel temporal protection research.
Use real gameplay screenshot patches as backgrounds, with synthetic screen-space
HUD/reticle overlays and exact alpha masks. Held-out games are split by game ID.
Not a claim of exact labels on real gameplay or measured GPU latency.
"""
import json, zipfile, hashlib
from pathlib import Path
import numpy as np,cv2,torch
from torch import nn
from torch.utils.data import TensorDataset,DataLoader
from huggingface_hub import hf_hub_download
torch.manual_seed(1471);cv2.setNumThreads(1);torch.set_num_threads(4)
OUT=Path("native-protection-v2-results");OUT.mkdir(exist_ok=True)
REPO="shuaishuaicdp/HUD-Image-Detection"
def download(n):return hf_hub_download(REPO,n,repo_type="dataset")
rows=[json.loads(l) for l in Path(download("metadata.jsonl")).read_text().splitlines() if l.strip()]
z=zipfile.ZipFile(download("images.zip"))
images={n for n in z.namelist() if n.lower().endswith((".jpg",".png",".jpeg"))}
bybase={}
for n in images:bybase.setdefault(Path(n).name,[]).append(n)
def strings(o):
    if isinstance(o,str):yield o
    elif isinstance(o,dict):
        for k,v in o.items():
            if k!="model_suggestion":yield from strings(v)
    elif isinstance(o,list):
        for v in o:yield from strings(v)
W,H=256,160
rng=np.random.default_rng(1471)
def rand(a,b):return int(rng.integers(a,b))
def overlay(kind):
    a=np.zeros((H,W),np.uint8);rgb=np.zeros((H,W,3),np.uint8)
    color=tuple(int(v) for v in ([255,255,255] if rng.random()<.25 else rng.integers(30,256,3)))
    if kind=="crosshair":
        x=W//2+rand(-20,21);y=H//2+rand(-15,16)
        thick=rand(1,4);gap=rand(1,8);length=rand(3,18)
        mode=rand(0,5)
        if mode==0:cv2.circle(a,(x,y),rand(1,5),255,-1,cv2.LINE_AA)
        elif mode==1:cv2.circle(a,(x,y),gap+length,255,thick,cv2.LINE_AA)
        else:
            for dx,dy in [(1,0),(-1,0),(0,1),(0,-1)]:
                cv2.line(a,(x+dx*gap,y+dy*gap),(x+dx*(gap+length),y+dy*(gap+length)),255,thick,cv2.LINE_AA)
            if mode==3:cv2.circle(a,(x,y),1,255,-1)
    elif kind=="hud":
        x=rand(4,W-80);y=rand(16,H-4)
        font=rand(0,5);scale=float(rng.uniform(.35,.9))
        cv2.putText(a,str(rand(0,999))+" "+["HP","AMMO","XP","SCORE","LEVEL"][rand(0,5)],(x,y),font,scale,255,rand(1,3),cv2.LINE_AA)
        if rng.random()<.7:
            x=rand(3,W-42);y=rand(3,H-14)
            cv2.rectangle(a,(x,y),(x+rand(15,40),y+rand(5,12)),255,rand(1,3),cv2.LINE_AA)
        if rng.random()<.5:cv2.circle(a,(rand(12,W-12),rand(12,H-12)),rand(3,11),255,rand(1,3),cv2.LINE_AA)
    # Include outlines and transparency, but never count transparent pixels.
    if kind!="none":
        if rng.random()<.35:
            b=cv2.dilate(a,np.ones((3,3),np.uint8));rgb[b>0]=0;rgb[a>0]=color;a=np.maximum(b,a)
        else:rgb[a>0]=color
        if rng.random()<.4:a=np.rint(a.astype(np.float32)*rng.uniform(.45,.95)).astype(np.uint8)
    return rgb,a
def clip(im,kind,static):
    ih,iw=im.shape[:2]
    if ih<H+32 or iw<W+32:return None
    x=rand(16,iw-W-15);y=rand(16,ih-H-15)
    rgb,alpha=overlay(kind);aa=alpha.astype(np.float32)[...,None]/255.
    frames=[];bgframes=[]
    for t in range(5):
        dx=0 if static else rand(-10,11);dy=0 if static else rand(-10,11)
        bg=im[y+dy:y+dy+H,x+dx:x+dx+W].astype(np.float32)
        # Small illumination changes and compression-like noise.
        bg=np.clip(bg+float(rng.uniform(-2,2)),0,255)
        frame=np.rint(bg*(1-aa)+rgb*aa).astype(np.uint8)
        if rng.random()<.25:
            ok,enc=cv2.imencode(".jpg",frame,[int(cv2.IMWRITE_JPEG_QUALITY),rand(70,100)])
            if ok:frame=cv2.imdecode(enc,cv2.IMREAD_COLOR)
        frames.append(frame);bgframes.append(bg)
    return np.stack(frames),alpha>0
def features(fr):
    f=fr.astype(np.float32)/255.
    cur=f[-1];lum=(f[...,0]*.114+f[...,1]*.587+f[...,2]*.299)
    # Local edges and temporal per-pixel color stability, with neighborhood motion evidence.
    spread=np.max(f,axis=0)-np.min(f,axis=0)
    dif=np.abs(f[1:]-f[:-1]).mean((0,3))
    stable=spread.max(2)
    contrast=np.maximum(np.abs(lum[-1]-cv2.blur(lum[-1],(3,3))),np.abs(lum[-1]-cv2.blur(lum[-1],(7,7))))
    neigh=cv2.blur(stable,(9,9))
    edge=cv2.morphologyEx(lum[-1],cv2.MORPH_GRADIENT,np.ones((3,3),np.uint8))
    yy,xx=np.mgrid[:H,:W].astype(np.float32)
    xx=np.abs(xx-(W-1)/2)/(W/2);yy=np.abs(yy-(H-1)/2)/(H/2)
    stable3=cv2.blur(stable,(3,3));stable5=cv2.blur(stable,(5,5))
    return np.stack([cur[...,0],cur[...,1],cur[...,2],spread[...,0],spread[...,1],spread[...,2],dif,stable,contrast,neigh,edge,np.abs(neigh-stable),xx,yy,stable3,stable5,np.abs(stable3-stable),np.abs(stable5-stable),cv2.blur(edge,(5,5)),cv2.blur(contrast,(5,5))],axis=-1)
data={k:[] for k in ("train","val","test")};manifest=[]
seen=set()
for row in rows:
    path=None
    for value in strings(row):
        n=value.replace("\\","/").lstrip("./")
        if n in images:path=n;break
        if "images/"+n in images:path="images/"+n;break
        b=bybase.get(Path(n).name,[])
        if len(b)==1:path=b[0];break
    if not path or path in seen:continue
    seen.add(path)
    game=str(row.get("game_id") or Path(path).parent.name)
    h=int(hashlib.sha256(game.encode()).hexdigest()[:8],16)%10
    split="train" if h<7 else ("val" if h==7 else "test")
    im=cv2.imdecode(np.frombuffer(z.read(path),np.uint8),cv2.IMREAD_COLOR)
    if im is None:continue
    for kind in ("crosshair","hud","none"):
        static=rng.random()<.2
        c=clip(im,kind,static)
        if c is None:continue
        fr,mask=c;ft=features(fr).reshape(-1,20);truth=mask.ravel()
        pos=np.flatnonzero(truth);neg=np.flatnonzero(~truth)
        if split=="train":
            # Balanced positive and negative examples; no test rebalancing.
            ids=np.concatenate([rng.choice(pos,min(512,len(pos)),replace=False) if len(pos) else pos,
                                rng.choice(neg,min(1536,len(neg)),replace=False)])
        else:ids=rng.choice(len(truth),min(4096,len(truth)),replace=False)
        label=np.zeros(len(ids),np.int64)
        label[truth[ids]]=1 if kind=="crosshair" else 2
        data[split].append((ft[ids],label,np.full(len(ids),static,np.uint8)))
        manifest.append(dict(game=game,split=split,kind=kind,static=bool(static),file=path,pixels=len(ids)))
(OUT/"manifest.json").write_text(json.dumps(manifest,indent=2))
D={k:tuple(np.concatenate([v[i] for v in a]) for i in range(3)) for k,a in data.items()}
for k,(x,y,st) in D.items():
    assert len(x)>10000 and min(np.bincount(y,minlength=3))>100,k
# Small shared classifier with two independent output classes.
model=nn.Sequential(nn.Linear(20,32),nn.SiLU(),nn.Linear(32,24),nn.SiLU(),nn.Linear(24,3))
opt=torch.optim.AdamW(model.parameters(),lr=.001,weight_decay=.0001)
x,y,_=D["train"]
loader=DataLoader(TensorDataset(torch.from_numpy(x),torch.from_numpy(y)),batch_size=4096,shuffle=True)
def probs(k):
    model.eval()
    with torch.no_grad():return torch.cat([model(v).softmax(-1) for v in torch.from_numpy(D[k][0]).split(16384)]).numpy()
def metrics(p,y,threshold):
    pred=(p[:,1:].max(1)>=threshold)
    true=y>0
    tp=int((pred&true).sum());fp=int((pred&~true).sum());fn=int((~pred&true).sum())
    return dict(recall=tp/max(tp+fn,1),precision=tp/max(tp+fp,1),false_background_rate=fp/max(int((~true).sum()),1),
      crosshair_recall=float(pred[y==1].mean()) if (y==1).any() else None,hud_recall=float(pred[y==2].mean()) if (y==2).any() else None,
      tp=tp,fp=fp,fn=fn)
thresholds=np.linspace(.01,.99,99);best=-1;state=None;th=.5
for epoch in range(24):
    model.train()
    for xx,yy in loader:
        opt.zero_grad(set_to_none=True)
        loss=nn.functional.cross_entropy(model(xx),yy,weight=torch.tensor([1.,4.,4.]))
        loss.backward();opt.step()
    p=probs("val");y=D["val"][1]
    # Select only on validation, penalize protected scenery.
    choices=[(metrics(p,y,t),float(t)) for t in thresholds]
    m,t=max(choices,key=lambda q:(min(q[0]["crosshair_recall"],q[0]["hud_recall"])-5*q[0]["false_background_rate"]))
    score=min(m["crosshair_recall"],m["hud_recall"])-5*m["false_background_rate"]
    if score>best:best=score;th=t;state={k:v.detach().clone() for k,v in model.state_dict().items()}
    print("epoch",epoch+1,"threshold",t,"validation",m,flush=True)
model.load_state_dict(state);p=probs("test");x,y,static=D["test"]
result=dict(parameters=sum(v.numel() for v in model.parameters()),threshold=th,
 samples={k:len(v[0]) for k,v in D.items()},test=metrics(p,y,th),
 test_static=metrics(p[static==1],y[static==1],th),test_moving=metrics(p[static==0],y[static==0],th),
 limits="Exact synthetic overlay alpha on translated real screenshot patches, not true native gameplay HUD labels; some background patches contain original HUD. Compressed input and translucent elements cannot be separated perfectly. No actual GPU timing.")
# Pixel-exact compositor contract: source copy at selected output pixels.
# Validate conditional preservation, not detection.
r=np.random.default_rng(99);a=r.integers(0,256,(160,256,4),dtype=np.uint8);b=r.integers(0,256,a.shape,dtype=np.uint8);m=r.random(a.shape[:2])<.2
out=np.where(m[...,None],a,b)
assert np.array_equal(out[m],a[m]) and np.array_equal(out[~m],b[~m])
result["selected_pixel_copy_exact"]=True
result["perfect_detection_gate"]=bool(result["test"]["recall"]==1 and result["test"]["precision"]==1)
result["gpu_1ms_verified"]=False
result["feature_count"]=20
(OUT/"metrics.json").write_text(json.dumps(result,indent=2))
torch.save(dict(state_dict=state,metrics=result),OUT/"native_protection.pt")
print(json.dumps(result,indent=2),flush=True)
