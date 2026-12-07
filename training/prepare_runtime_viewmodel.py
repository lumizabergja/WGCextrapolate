"""Rendered CS2 only. Reuse masks and re-decode actual temporal input.
4:3 crop/resize is augmentation, not native game-engine FOV ground truth."""
import json,cv2,numpy as np,torch,av
from pathlib import Path
from PIL import Image
from runtime_student import protection_rows,confidence
from focused_sources import sources
from transformers import AutoProcessor,AutoModelForZeroShotObjectDetection,SamModel,SamProcessor
torch.set_num_threads(4);cv2.setNumThreads(1);torch.manual_seed(193)
W,H=384,216
rng=np.random.default_rng(193)
dp=det=sp=sam=None
def init_teacher():
    global dp,det,sp,sam
    if dp is None:
        dp=AutoProcessor.from_pretrained("IDEA-Research/grounding-dino-tiny")
        det=AutoModelForZeroShotObjectDetection.from_pretrained("IDEA-Research/grounding-dino-tiny").eval()
        sp=SamProcessor.from_pretrained("facebook/sam-vit-base")
        sam=SamModel.from_pretrained("facebook/sam-vit-base").eval()
@torch.inference_mode()
def labels(rgb):
    im=Image.fromarray(rgb);h,w=rgb.shape[:2]
    text="first person video game player's gloved hands. first person video game player's forearms. first person video game held gun."
    inp=dp(images=im,text=text,return_tensors="pt")
    out=det(**inp)
    res=dp.post_process_grounded_object_detection(out,inp.input_ids,threshold=.30,text_threshold=.25,target_sizes=[(h,w)])[0]
    words=res.get("text_labels",res.get("labels",[]))
    candidates=[]
    for box,score,label in zip(res["boxes"].tolist(),res["scores"].tolist(),words):
        x1,y1,x2,y2=box
        # Screen-attached foreground prior; discard tiny/distant objects,
        # distant enemies and ambiguous detections above the lower screen.
        if y2<h*.63 or (x2-x1)*(y2-y1)<w*h*.008 or y1>h*.98:continue
        if not isinstance(label,str):continue
        cls=0 if any(t in label.lower() for t in ("hand","arm","glove")) else 1 if "gun" in label.lower() else -1
        if cls>=0:candidates.append((box,score,cls))
    candidates=sorted(candidates,key=lambda b:b[1],reverse=True)[:6]
    if not candidates:return None
    inp=sp(images=im,input_boxes=[[v[0] for v in candidates]],return_tensors="pt")
    out=sam(**inp,multimask_output=False)
    masks=sp.image_processor.post_process_masks(out.pred_masks.cpu(),inp["original_sizes"].cpu(),inp["reshaped_input_sizes"].cpu())[0]
    y=np.zeros((2,h,w),np.uint8);known=np.zeros(2,np.uint8)
    for i,(_,score,cls) in enumerate(candidates):
        m=masks[i,0].numpy().astype(bool)
        if float(out.iou_scores[0,i,0])<.75 or not .005<m.mean()<.65:continue
        if not m[int(h*.63):].any():continue
        y[cls]|=m;known[cls]=1
    if not known.any():return None
    # Unknown class is ignored rather than labelled as absent.
    yr=np.stack([cv2.resize(m,(W,H),interpolation=cv2.INTER_NEAREST) for m in y])
    x=cv2.resize(rgb,(W,H),interpolation=cv2.INTER_AREA).transpose(2,0,1).copy()
    return x,yr,known

CACHE=Path("cache");OUT=Path("viewmodel-native");OUT.mkdir(exist_ok=True)
manifest={}
for s in ("train","val","test"):
    root=CACHE/("viewmodel-v2-labels-"+s)
    for d in json.loads((root/"manifest.json").read_text()):
        manifest.setdefault(d["video"],[]).append((s,d,root/d["file"]))
def read_window(v,st,pos):
    v.seek(int(max(0,pos-.5)/float(st.time_base)),stream=st,backward=True,any_frame=False)
    frames=[];times=[]
    for f in v.decode(st):
        if f.pts is None:continue
        t=float(f.pts*st.time_base)
        if t<pos-.35:continue
        frames.append(f.to_ndarray(format="bgr24"));times.append(t)
        if len(frames)>5:frames.pop(0);times.pop(0)
        if t>=pos-1e-5:
            if len(frames)<5 or abs(t-pos)>.09 or max(np.diff(times))>.1:return None
            return frames,t
    return None
def preview(frame):
    return cv2.resize(cv2.cvtColor(cv2.resize(frame,(640,360),interpolation=cv2.INTER_AREA),cv2.COLOR_BGR2RGB),(W,H),interpolation=cv2.INTER_AREA).transpose(2,0,1).copy()
flow_est=cv2.DISOpticalFlow_create(cv2.DISOPTICAL_FLOW_PRESET_FAST)
flow_est.setUseSpatialPropagation(True)
def rows(frames,mask,known,variant):
    h,w=frames[-1].shape[:2]
    if h<160 or w<256 or any(f.shape!=frames[-1].shape for f in frames):return None
    masks=np.stack([cv2.resize(a,(w,h),interpolation=cv2.INTER_NEAREST) for a in mask])
    if variant!="native":
        cw=min(w,int(h*4/3));ch=min(h,int(w*3/4));x=(w-cw)//2;y=(h-ch)//2
        target=(1280,960) if variant=="1280x960" else (1440,1080)
        frames=[cv2.resize(f[y:y+ch,x:x+cw],target,interpolation=cv2.INTER_LINEAR) for f in frames]
        masks=np.stack([cv2.resize(a[y:y+ch,x:x+cw],target,interpolation=cv2.INTER_NEAREST) for a in masks])
        h,w=target[1],target[0]
    gray=np.stack([np.rint(f[...,0]*.0722+f[...,1]*.7152+f[...,2]*.2126).astype(np.uint8) for f in frames])
    small=[cv2.resize(f,(640,360),interpolation=cv2.INTER_AREA) for f in gray[-2:]]
    f=flow_est.calc(small[1],small[0],None)
    if f is None or not np.isfinite(f).all():return None
    f=cv2.resize(f,(w,h),interpolation=cv2.INTER_LINEAR)*np.array([w/640,h/360],np.float32)
    g=gray.astype(np.float32)/255.;prior=np.zeros((h,w),np.float32)
    for j in range(1,4):prior=confidence(g[j-1],g[j],prior)
    # Work in bounded native-pixel patches, retaining full-image coordinates.
    samples=[]
    for cls in range(2):
        if not known[cls]:continue
        yy,xx=np.where(masks[cls]>0)
        if not len(xx):continue
        for attempt in range(3):
            n=int(rng.integers(len(xx)));x=int(np.clip(xx[n]-128,0,w-256));y=int(np.clip(yy[n]-80,0,h-160))
            sl=np.s_[y:y+160,x:x+256]
            ft=protection_rows(g[:,sl[0],sl[1]],f[sl],prior[sl],(x,y),(w,h)).reshape(-1,32)
            labs=masks[:,sl[0],sl[1]].reshape(2,-1).T.astype(np.float32)
            labs[:,np.asarray(known)==0]=-1
            pos=np.flatnonzero(labs[:,cls]>0);neg=np.flatnonzero(labs[:,cls]==0)
            ids=np.concatenate([rng.choice(pos,min(384,len(pos)),False),rng.choice(neg,min(768,len(neg)),False)])
            for game in (0,1):
                q=ft[ids].copy();q[:,24+game]=1;q[:,27]=float(w/h<1.5)
                samples.append((q,labs[ids]))
    return samples
report={s:dict(frames=0,classes=[0,0],videos=[set(),set()]) for s in ("train","val","test")}
def save(s,name,frames,mask,known):
    variants=["native","1280x960","1440x1080"]
    allrows=[]
    for variant in variants:
        z=rows(frames,mask,known,variant)
        if z:allrows+=z
    if not allrows:return
    r=report[s];r["frames"]+=1
    for k in range(2):
        if known[k] and mask[k].any():r["classes"][k]+=1;r["videos"][k].add(name)
    x=np.concatenate([q[0] for q in allrows]);y=np.concatenate([q[1] for q in allrows])
    np.savez_compressed(OUT/f"{s}-{r['frames']:03d}.npz",x=x,y=y)
    print(s,name,"accepted",r["frames"],"class_counts",r["classes"],flush=True)
for i,(name,entry) in enumerate(sources("cs2")):
    if i>=18:break
    s="val" if i%5==0 else "test" if i%5==1 else "train"
    if name not in manifest and s!="val":continue
    with av.open(entry) as v:
        st=v.streams.video[0];duration=float(st.duration*st.time_base) if st.duration else float(v.duration or 0)/1e6
        for ss,d,path in manifest.get(name,[]):
            assert ss==s
            win=read_window(v,st,float(d["seconds"]))
            if win is None:continue
            frames,_=win
            with np.load(path,allow_pickle=False) as z:
                err=np.abs(preview(frames[-1]).astype(np.float32)-z["x"]).mean()
                if err>12:
                    print("cache mismatch",name,err,flush=True);continue
                save(s,name,frames,z["y"],z["known"])
        if s=="val" and (min(report[s]["classes"])<5 or min(map(len,report[s]["videos"]))<2):
            init_teacher()
            for q in (.17,.31,.46,.61,.73,.91):
                win=read_window(v,st,min(duration-2,duration*q))
                if win is None:continue
                frames,_=win
                rgb=cv2.cvtColor(cv2.resize(frames[-1],(640,360),interpolation=cv2.INTER_AREA),cv2.COLOR_BGR2RGB)
                z=labels(rgb)
                if z is not None:save(s,name,frames,z[1],z[2])
                if min(report[s]["classes"])>=5 and min(map(len,report[s]["videos"]))>=2:break
result={s:dict(frames=r["frames"],classes=r["classes"],videos=[len(v) for v in r["videos"]]) for s,r in report.items()}
(OUT/"summary.json").write_text(json.dumps(result,indent=2));print(json.dumps(result),flush=True)
for s,r in result.items():
    if min(r["classes"])<3 or min(r["videos"])<2:raise RuntimeError("Insufficient viewmodel pseudo masks: "+s)
