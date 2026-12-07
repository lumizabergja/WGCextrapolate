"""Training-only game viewmodel protection, not real-world weapon detection.
Teacher pseudo-labels on rendered game screenshots only. No deployment.
"""
import json,random,tarfile
from pathlib import Path
import av,cv2,numpy as np,torch
from PIL import Image
from torch import nn
from torch.utils.data import DataLoader,TensorDataset
from transformers import AutoProcessor,AutoModelForZeroShotObjectDetection,SamModel,SamProcessor
from huggingface_hub import HfFileSystem
torch.manual_seed(193);random.seed(193);torch.set_num_threads(4);cv2.setNumThreads(1)
OUT=Path("viewmodel-results");OUT.mkdir(exist_ok=True)
ROOT="datasets/LumineResearch/Lumine2-data"
GAMES={"train":["counter_strike_2","battlefield_4","atomic_heart","deep_rock_galactic","cyberpunk2077","borderlands_4"],
"val":["call_of_duty_black_ops_iii","far_cry_primal"],"test":["escape_from_tarkov","call_of_duty_modern_warfare_ii"]}
fs=HfFileSystem()
dp=AutoProcessor.from_pretrained("IDEA-Research/grounding-dino-tiny")
det=AutoModelForZeroShotObjectDetection.from_pretrained("IDEA-Research/grounding-dino-tiny").eval()
sp=SamProcessor.from_pretrained("facebook/sam-vit-base")
sam=SamModel.from_pretrained("facebook/sam-vit-base").eval()
W,H=384,216
data={k:[] for k in GAMES};manifest=[]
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

def frames(ar,member):
    with av.open(ar.extractfile(member)) as v:
        st=v.streams.video[0]
        duration=float(st.duration*st.time_base) if st.duration else float(v.duration or 0)/1e6
        if duration<3:return
        for q in (.08,.23,.39,.53,.69,.83):
            pos=duration*q
            v.seek(int(pos/st.time_base),stream=st,backward=True,any_frame=False)
            for frame in v.decode(st):
                if frame.pts is not None and float(frame.pts*st.time_base)>=pos:
                    yield frame.reformat(width=640,height=360,format="rgb24").to_ndarray(),pos
                    break

review=[]
for split,games in GAMES.items():
    for game in games:
        count=0;attempted=0
        try:
            for shard in sorted(fs.glob(f"{ROOT}/{game}/shards/*.tar"))[:2]:
                if count>=24:break
                with fs.open(shard,"rb",block_size=4*1024*1024) as f,tarfile.open(fileobj=f,mode="r:") as ar:
                    videos=0
                    for member in ar:
                        if not member.isfile() or not member.name.lower().endswith((".mp4",".mkv",".mov")):continue
                        videos+=1
                        for rgb,pos in frames(ar,member):
                            attempted+=1
                            z=labels(rgb)
                            if z is None:continue
                            data[split].append(z);count+=1
                            manifest.append(dict(split=split,game=game,shard=shard,video=member.name,seconds=pos,classes=z[2].tolist()))
                            if len(review)<48 and (count<=2 or split=="test"):
                                x,y,_=z
                                im=x.transpose(1,2,0).copy()
                                overlay=im.copy();overlay[y[0]>0]=[30,230,90];overlay[y[1]>0]=[230,130,30]
                                im=cv2.addWeighted(im,.6,overlay,.4,0)
                                review.append(im)
                        if videos>=3 or count>=24:break
        except Exception as e:print("DATA ERROR",game,repr(e),flush=True)
        print(game,"attempted",attempted,"accepted",count,flush=True)
        (OUT/"manifest.json").write_text(json.dumps(manifest,indent=2))
if review:
    while len(review)%4:review.append(np.zeros_like(review[0]))
    sheet=np.concatenate([np.concatenate(review[i:i+4],axis=1) for i in range(0,len(review),4)],axis=0)
    cv2.imwrite(str(OUT/"pseudo-mask-review.jpg"),sheet[:,:,::-1])
for k,items in data.items():
    if len({m["game"] for m in manifest if m["split"]==k})<2 or len(items)<12 or np.stack([z[2] for z in items]).sum(0).min()<5:
        raise RuntimeError("Insufficient accepted pseudo labels for "+k)
class Net(nn.Module):
    def __init__(self):
        super().__init__()
        self.stem=nn.Sequential(nn.Conv2d(5,16,3,2,1),nn.SiLU(),nn.Conv2d(16,16,3,1,1,groups=16),nn.Conv2d(16,24,1),nn.SiLU())
        self.ctx=nn.Sequential(nn.Conv2d(24,24,3,2,1,groups=24),nn.Conv2d(24,32,1),nn.SiLU(),nn.Conv2d(32,32,3,1,2,dilation=2,groups=32),nn.Conv2d(32,24,1),nn.SiLU())
        self.head=nn.Sequential(nn.Conv2d(48,16,1),nn.SiLU(),nn.Conv2d(16,2,1))
    def forward(self,x):
        b,c,h,w=x.shape
        yy,xx=torch.meshgrid(torch.linspace(-1,1,h,device=x.device),torch.linspace(-1,1,w,device=x.device),indexing="ij")
        a=self.stem(torch.cat([x,torch.stack([xx,yy])[None].expand(b,-1,-1,-1)],1))
        z=nn.functional.interpolate(self.ctx(a),size=a.shape[-2:],mode="bilinear",align_corners=False)
        return nn.functional.interpolate(self.head(torch.cat([a,z],1)),size=(h,w),mode="bilinear",align_corners=False)
loaders={}
for k,items in data.items():
    x,y,known=zip(*items)
    loaders[k]=DataLoader(TensorDataset(*(torch.from_numpy(np.stack(q)) for q in (x,y,known))),batch_size=8,shuffle=k=="train")
model=Net();opt=torch.optim.AdamW(model.parameters(),lr=.002)
def score(k):
    model.eval();inter=torch.zeros(2);union=torch.zeros(2);pos=torch.zeros(2);pred=torch.zeros(2)
    with torch.no_grad():
        for x,y,known in loaders[k]:
            p=model(x.float()/255).sigmoid()>.5;y=y.bool();valid=known.bool()[:,:,None,None]
            inter+=(p&y&valid).sum((0,2,3));union+=((p|y)&valid).sum((0,2,3));pos+=(y&valid).sum((0,2,3));pred+=(p&valid).sum((0,2,3))
    return inter/union.clamp_min(1),inter/pos.clamp_min(1),inter/pred.clamp_min(1)
best=-1;state=None
for epoch in range(24):
    model.train()
    for x,y,known in loaders["train"]:
        x=x.float()/255;y=y.float();valid=known.float()[:,:,None,None]
        if torch.rand(())<.5:x=x.flip(-1);y=y.flip(-1)
        x=(x*(.8+.4*torch.rand(x.shape[0],1,1,1))).clamp(0,1)
        opt.zero_grad(set_to_none=True);logits=model(x);p=logits.sigmoid()
        bce=nn.functional.binary_cross_entropy_with_logits(logits,y,reduction="none")
        loss=(bce*valid*(1+2*y)).sum()/(valid.sum()*H*W).clamp_min(1)
        dice=1-(2*(p*y*valid).sum()+1)/(((p+y)*valid).sum()+1)
        (loss+dice).backward();opt.step()
    iou,rec,prec=score("val")
    if iou.mean().item()>best:best=iou.mean().item();state={k:v.detach().clone() for k,v in model.state_dict().items()}
    print("epoch",epoch+1,"teacher mask validation IoU",iou.tolist(),flush=True)
model.load_state_dict(state);iou,rec,prec=score("test")
metrics=dict(classes=["first-person hands/forearms","rendered held viewmodel"],images={k:len(v) for k,v in data.items()},
 test_teacher_iou=iou.tolist(),test_teacher_recall=rec.tolist(),test_teacher_precision=prec.tolist(),
 parameters=sum(p.numel() for p in model.parameters()),limitations="Teacher pseudo labels, not human-verified ground truth. Does not establish native quality, absence detection, animation correctness, or RTX latency. No application integration.")
(OUT/"metrics.json").write_text(json.dumps(metrics,indent=2))
torch.save(dict(state_dict=state,metrics=metrics),OUT/"viewmodel.pt")
print(json.dumps(metrics,indent=2),flush=True)
