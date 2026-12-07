"""CS2 rendered-viewmodel pseudo-label cache, split by recording."""
import sys,json,cv2,numpy as np,torch
from pathlib import Path
from PIL import Image
from transformers import AutoProcessor,AutoModelForZeroShotObjectDetection,SamModel,SamProcessor
from focused_sources import sources,sample
split=sys.argv[1];assert split in ("train","val","test")
OUT=Path("viewmodel-v2-labels-"+split);OUT.mkdir(exist_ok=True)
torch.manual_seed(193);torch.set_num_threads(4);cv2.setNumThreads(1)
W,H=384,216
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

def partition(i):return "val" if i%5==0 else "test" if i%5==1 else "train"
manifest=[];attempted=0;accepted=0;videos=set()
for i,(name,entry) in enumerate(sources("cs2")):
    if i>=18:break
    if partition(i)!=split:continue
    print("VIDEO START",split,i,name,flush=True)
    try:
        for frames,times,fps in sample(entry,"cs2","protection"):
            attempted+=1
            print("FRAME START",split,name,times[0],"attempt",attempted,flush=True)
            rgb=cv2.cvtColor(cv2.resize(frames[0],(640,360),interpolation=cv2.INTER_AREA),cv2.COLOR_BGR2RGB)
            z=labels(rgb)
            if z is not None:
                x,y,known=z
                dest=OUT/f"{i:02d}-{attempted:04d}.npz"
                np.savez_compressed(dest,x=x,y=y,known=known)
                manifest.append(dict(video=name,seconds=times[0],split=split,file=dest.name,classes=known.tolist()))
                videos.add(name);accepted+=1
                (OUT/"manifest.json").write_text(json.dumps(manifest,indent=2))
                if accepted<=8:
                    im=x.transpose(1,2,0).copy();overlay=im.copy()
                    overlay[y[0]>0]=[30,230,90];overlay[y[1]>0]=[230,130,30]
                    cv2.imwrite(str(OUT/f"review-{accepted}.jpg"),cv2.addWeighted(im,.6,overlay,.4,0)[:,:,::-1])
            print("FRAME DONE",split,"attempted",attempted,"accepted",accepted,flush=True)
    except Exception as e:print("VIDEO ERROR",name,repr(e),flush=True)
counts=np.sum([m["classes"] for m in manifest],axis=0).tolist() if manifest else [0,0]
summary=dict(split=split,attempted=attempted,accepted=accepted,videos=len(videos),class_counts=counts,labels="teacher pseudo masks; rendered CS2 footage only")
(OUT/"summary.json").write_text(json.dumps(summary,indent=2));print(json.dumps(summary),flush=True)
if len(videos)<2 or min(counts)<3:raise RuntimeError("Too few accepted masks for a meaningful split")
