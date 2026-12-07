"""Per-title HUD and reticle/cursor study on actual gameplay backgrounds.
Exact synthetic labels, not human verified native HUD segmentation."""
import sys,json,cv2,numpy as np,torch
from pathlib import Path
from torch import nn
from torch.utils.data import DataLoader,TensorDataset
from focused_sources import sources,sample
game=sys.argv[1];OUT=Path("focused-"+game+"-protection");OUT.mkdir(exist_ok=True)
W,H=256,160
rng=np.random.default_rng(171);torch.manual_seed(171);torch.set_num_threads(4);cv2.setNumThreads(1)
def rand(a,b):return int(rng.integers(a,b))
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

def overlay(kind):
    a=np.zeros((H,W),np.uint8);rgb=np.zeros((H,W,3),np.uint8)
    color=tuple(int(x) for x in rng.choice(np.array([[255,255,255],[50,255,50],[255,255,0],[30,190,255],[200,200,200],[40,40,255]],np.uint8),axis=0))
    if kind==1:
        if game=="cs2":
            x=W//2+rand(-6,7);y=H//2+rand(-6,7);gap=rand(0,9);length=rand(2,16);thick=rand(1,4)
            if rng.random()<.2:cv2.circle(a,(x,y),rand(1,4),255,-1,cv2.LINE_AA)
            else:
                for dx,dy in [(1,0),(-1,0),(0,1),(0,-1)]:cv2.line(a,(x+dx*gap,y+dy*gap),(x+dx*(gap+length),y+dy*(gap+length)),255,thick,cv2.LINE_AA)
                if rng.random()<.3:cv2.circle(a,(x,y),1,255,-1)
        else:
            # LoL has a pointer/targeting cursor, not an always-centred FPS reticle.
            x=rand(20,W-25);y=rand(20,H-30);k=rand(1,3)
            pts=np.array([(x,y),(x+3*k,y+14*k),(x+6*k,y+10*k),(x+10*k,y+15*k),(x+12*k,y+12*k),(x+8*k,y+8*k),(x+14*k,y+6*k)],np.int32)
            cv2.fillPoly(a,[pts],255,cv2.LINE_AA)
    elif kind==2:
        x=rand(4,W-92);y=rand(15,H-5)
        if game=="cs2":
            cv2.putText(a,str(rand(0,100))+"  "+str(rand(0,30)),(x,y),cv2.FONT_HERSHEY_SIMPLEX,float(rng.uniform(.35,.75)),255,rand(1,3),cv2.LINE_AA)
            if rng.random()<.5:cv2.rectangle(a,(x,y-12),(x+rand(16,55),y-9),255,-1)
        else:
            cv2.putText(a,str(rand(1,19))+"  "+str(rand(0,999)),(x,y),cv2.FONT_HERSHEY_SIMPLEX,float(rng.uniform(.3,.65)),255,1,cv2.LINE_AA)
            for j in range(rand(2,5)):
                xx=x+j*18;yy=max(0,y-32)
                cv2.rectangle(a,(xx,yy),(xx+15,yy+15),255,1)
                cv2.rectangle(a,(xx+2,yy+11),(xx+13,yy+13),255,-1)
            if rng.random()<.5:cv2.rectangle(a,(x,y-5),(x+rand(20,70),y-2),255,-1)
    rgb[a>0]=color
    if kind and rng.random()<.4:
        b=cv2.dilate(a,np.ones((3,3),np.uint8));a=np.maximum(a,b)
    if kind and rng.random()<.35:a=np.rint(a.astype(np.float32)*rng.uniform(.5,1)).astype(np.uint8)
    return rgb,a
def examples(im,kind,s):
    ih,iw=im.shape[:2]
    if ih<H+32 or iw<W+32:return None
    x=rand(16,iw-W-15);y=rand(16,ih-H-15)
    rgb,alpha=overlay(kind);aa=alpha[...,None].astype(np.float32)/255
    frames=[];static=rng.random()<.2
    for _ in range(5):
        dx=0 if static else rand(-10,11);dy=0 if static else rand(-10,11)
        bg=im[y+dy:y+dy+H,x+dx:x+dx+W].astype(np.float32)
        fr=np.rint(np.clip(bg+rng.uniform(-2,2),0,255)*(1-aa)+rgb*aa).astype(np.uint8)
        if rng.random()<.25:
            ok,enc=cv2.imencode(".jpg",fr,[int(cv2.IMWRITE_JPEG_QUALITY),rand(75,100)])
            if ok:fr=cv2.imdecode(enc,cv2.IMREAD_COLOR)
        frames.append(fr)
    truth=alpha.ravel()>0;ft=features(np.stack(frames)).reshape(-1,20)
    if s=="train":
        pos=np.flatnonzero(truth);neg=np.flatnonzero(~truth)
        ids=np.concatenate([rng.choice(pos,min(512,len(pos)),replace=False),rng.choice(neg,min(2048,len(neg)),replace=False)])
    else:ids=rng.choice(len(truth),8192,replace=False)
    return ft[ids],np.where(truth[ids],kind,0).astype(np.int64)
data={s:[] for s in ("train","val","test")};manifest=[]
for i,(name,entry) in enumerate(sources(game)):
    s="val" if i%5==0 else "test" if i%5==1 else "train";n=0
    try:
        for frames,times,fps in sample(entry,game,"protection"):
            for _ in range(8):
                for kind in (0,1,2):
                    a=examples(frames[0],kind,s)
                    if a is not None:data[s].append(a);n+=len(a[0])
        if n:manifest.append(dict(video=name,split=s,pixels=n))
    except Exception as e:print("DECODE ERROR",name,repr(e),flush=True)
    (OUT/"manifest.json").write_text(json.dumps(manifest,indent=2))
    print(game,name,s,n,flush=True)
    if i>=17:break
if any(not a for a in data.values()):raise RuntimeError("Missing title-specific independent split")
D={s:(np.concatenate([a[0] for a in v]),np.concatenate([a[1] for a in v])) for s,v in data.items()}
for s,(x,y) in D.items():
    if min(np.bincount(y,minlength=3))<50:raise RuntimeError("Insufficient labels "+s)
model=nn.Sequential(nn.Linear(20,32),nn.SiLU(),nn.Linear(32,24),nn.SiLU(),nn.Linear(24,3))
old=torch.load("prior/native_protection.pt",map_location="cpu",weights_only=False);model.load_state_dict(old["state_dict"])
def probs(s):
    model.eval()
    with torch.no_grad():return torch.cat([model(q).softmax(-1) for q in torch.from_numpy(D[s][0]).split(16384)]).numpy()
def metrics(p,y,t):
    z=p[:,1:].max(1)>=t;truth=y>0
    tp=int((z&truth).sum());fp=int((z&~truth).sum());fn=int((~z&truth).sum())
    return dict(recall=tp/max(tp+fn,1),precision=tp/max(tp+fp,1),crosshair_or_cursor_recall=float(z[y==1].mean()),hud_recall=float(z[y==2].mean()),false_background_rate=fp/max(int((~truth).sum()),1))
def objective(m):
    r=m["recall"];p=m["precision"]
    return 5*r*p/max(4*p+r,1e-9)+.2*min(m["crosshair_or_cursor_recall"],m["hud_recall"])
def select():
    p=probs("val");y=D["val"][1]
    return max(((objective(metrics(p,y,t)),float(t),metrics(p,y,t)) for t in np.linspace(.15,.95,33)),key=lambda z:z[0])
prior=metrics(probs("test"),D["test"][1],float(old["metrics"]["threshold"]))
best,th,m=select();state={k:v.clone() for k,v in model.state_dict().items()};ep=0
def save():
    torch.save(dict(state_dict=state,threshold=th,epoch=ep,validation_score=best),OUT/"best.pt")
save()
x,y=D["train"];loader=DataLoader(TensorDataset(torch.from_numpy(x),torch.from_numpy(y)),batch_size=4096,shuffle=True)
opt=torch.optim.AdamW(model.parameters(),lr=.0004,weight_decay=.001)
for epoch in range(24):
    model.train()
    for xx,yy in loader:
        opt.zero_grad(set_to_none=True)
        loss=nn.functional.cross_entropy(model(xx),yy,weight=torch.tensor([1.,2.,2.]))
        loss.backward();opt.step()
    score,t,m=select()
    if score>best+1e-5:best=score;th=t;ep=epoch+1;state={k:v.clone() for k,v in model.state_dict().items()};save()
    print(game,"epoch",epoch+1,"validation",m,"threshold",t,flush=True)
    if epoch+1-ep>=8:break
model.load_state_dict(state);m=metrics(probs("test"),D["test"][1],th)
result=dict(game=game,prior_test=prior,test=m,epoch=ep,threshold=th,parameters=sum(v.numel() for v in model.parameters()),videos={s:sum(a["split"]==s for a in manifest) for s in D},samples={s:len(v[1]) for s,v in D.items()},limitations="Synthetic HUD/reticle/cursor on title-specific gameplay backgrounds; original HUD in background is unlabeled. Not true native mask accuracy, no GPU latency measurement. LoL source may be spectator footage.")
(OUT/"metrics.json").write_text(json.dumps(result,indent=2));print(json.dumps(result,indent=2),flush=True)
