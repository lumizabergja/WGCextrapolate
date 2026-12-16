"""Deterministic pilot training: RGB only, estimated global translation, flat geometry.

Synthetic moving backgrounds, independently moving sprites and stationary HUD.
No game footage or game-engine buffers. Train/validation use disjoint seeds.
"""
import argparse
import json
import math
from pathlib import Path
import torch
import torch.nn.functional as F
from external_extrass import ExternalExtraSS, prepare_inputs

def estimate_global(previous, current):
    # Phase correlation of luminance; current->previous pixel displacement.
    # Input is captured RGB only. Integer global translation, not V1's exact estimator.
    p=previous.mean(1); c=current.mean(1)
    h,w=p.shape[-2:]
    window=torch.hann_window(h,device=p.device)[:,None]*torch.hann_window(w,device=p.device)[None,:]
    p=(p-p.mean((-2,-1),keepdim=True))*window
    c=(c-c.mean((-2,-1),keepdim=True))*window
    cross=torch.fft.rfft2(p)*torch.fft.rfft2(c).conj()
    corr=torch.fft.irfft2(cross/cross.abs().clamp_min(1e-6),s=(h,w))
    idx=corr.flatten(1).argmax(1)
    x=idx%w; y=idx//w
    x=torch.where(x>w//2,x-w,x)
    y=torch.where(y>h//2,y-h,y)
    return torch.stack((x,y),1).float().clamp(-12,12)[:,:,None,None]

def scenes(seed,b,h,w):
    g=torch.Generator().manual_seed(seed)
    rand=lambda *shape: torch.rand(*shape,generator=g)
    # Texture layers with spatial frequencies and unseen canvas margins.
    ph,pw=h+40,w+40
    bg=F.interpolate(rand(b,3,8,12),size=(ph,pw),mode="bilinear",align_corners=False)
    bg=.65*bg+.22*F.interpolate(rand(b,3,20,28),size=(ph,pw),mode="bilinear",align_corners=False)+.13*rand(b,3,ph,pw)
    xx=torch.arange(w).float()[None,None,:].expand(b,h,w)
    yy=torch.arange(h).float()[None,:,None].expand(b,h,w)
    fps=torch.tensor([40.,60.,80.,100.,120.,144.,165.,200.,240.,300.])
    base=fps[torch.randint(len(fps),(b,),generator=g)]
    # Generate future slots for a 320 Hz output clock, with variable capture spacing.
    slots=torch.maximum(torch.ones_like(base),torch.floor(320/base))
    slot=torch.floor(rand(b)*slots)+1
    t=(slot*base/320).clamp(.05,1.25)
    vx=(rand(b)*2-1)*torch.minimum(torch.full_like(base,11.),440/base)
    vy=(rand(b)*2-1)*torch.minimum(torch.full_like(base,8.),280/base)
    ax=(rand(b)*2-1)*.9; ay=(rand(b)*2-1)*.7
    cx=rand(b,3)*(.6*w)+.2*w; cy=rand(b,3)*(.6*h)+.2*h
    ovx=(rand(b,3)*2-1)*5; ovy=(rand(b,3)*2-1)*3
    rx=rand(b,3)*(.09*w)+.035*w; ry=rand(b,3)*(.13*h)+.045*h
    colors=.15+.75*rand(b,3,3)
    hud=(rand(b)>.35)[:,None,None]
    def render(time):
        time=time[:,None,None]
        dx=time*vx[:,None,None]+.5*time*time*ax[:,None,None]
        dy=time*vy[:,None,None]+.5*time*time*ay[:,None,None]
        grid=torch.stack((2*(xx+20-dx)/(pw-1)-1,2*(yy+20-dy)/(ph-1)-1),-1)
        out=F.grid_sample(bg,grid,align_corners=True,padding_mode="border")
        for k in range(3):
            ox=xx-cx[:,k,None,None]-time*(vx+ovx[:,k])[:,None,None]
            oy=yy-cy[:,k,None,None]-time*(vy+ovy[:,k])[:,None,None]
            dist=torch.sqrt((ox/rx[:,k,None,None])**2+(oy/ry[:,k,None,None])**2+1e-8)
            mask=(1.3-dist).clamp(0,.3)/.3
            detail=.75+.25*torch.cos(.35*ox+.25*oy)
            sprite=colors[:,k,:,None,None]*detail[:,None]
            out=out*(1-mask[:,None])+sprite*mask[:,None]
        cross=(((xx-w//2).abs()<=1)&((yy-h//2).abs()<=4))|(((yy-h//2).abs()<=1)&((xx-w//2).abs()<=4))
        bar=(xx<.15*w)&(yy>.87*h)&(yy<.94*h)
        mask=(cross|bar)&hud
        return torch.where(mask[:,None],torch.full_like(out,.92),out).clamp(0,1)
    prev=render(-torch.ones(b));cur=render(torch.zeros(b));target=render(t)
    flow=estimate_global(prev,cur).expand(-1,-1,h,w).contiguous()
    return prev,cur,flow,t,target

def validation(model,device):
    model.eval(); totals=[0.,0.,0.]; n=0
    with torch.no_grad():
        for i in range(12):
            h,w=(48,96) if i%2==0 else (80,128)
            p,c,f,t,y=[x.to(device) for x in scenes(900000+i,4,h,w)]
            pred=model(p,c,f,t)
            fallback=prepare_inputs(p,c,f,t)[2]
            for j,out in enumerate((pred,fallback,c)):
                totals[j]+=(out-y).abs().sum().item()
            n+=y.numel()
    return dict(zip(("model_mae","global_warp_mae","repeat_mae"),[v/n for v in totals]))

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--upstream",required=True)
    p.add_argument("--steps",type=int,default=240)
    p.add_argument("--output",default="training-output")
    p.add_argument("--batch",type=int,default=4)
    a=p.parse_args()
    torch.manual_seed(41)
    torch.set_num_threads(min(4,torch.get_num_threads()))
    device="cuda" if torch.cuda.is_available() else "cpu"
    model=ExternalExtraSS(a.upstream).to(device)
    opt=torch.optim.AdamW(model.parameters(),lr=2e-4)
    output=Path(a.output);output.mkdir(parents=True,exist_ok=True)
    initial=validation(model,device);best=math.inf;history=[]
    print("initial",initial,flush=True)
    for step in range(1,a.steps+1):
        model.train()
        h,w=(80,128) if step%4==0 else (48,96)
        prev,cur,flow,t,y=[x.to(device) for x in scenes(1000+step,a.batch,h,w)]
        opt.zero_grad(set_to_none=True)
        pred=model(prev,cur,flow,t)
        loss=(pred-y).abs().mean()
        if not torch.isfinite(loss):raise RuntimeError("nonfinite loss")
        loss.backward()
        torch.nn.utils.clip_grad_norm_(model.parameters(),1.)
        opt.step()
        if step%30==0 or step==a.steps:
            metrics=validation(model,device)
            metrics.update(step=step,train_mae=loss.item())
            history.append(metrics)
            print(metrics,flush=True)
            if metrics["model_mae"]<best:
                best=metrics["model_mae"]
                torch.save(model.state_dict(),output/"external_extrass_global.pt")
    selected=min(history,key=lambda x:x["model_mae"])
    report={"device":device,"training_steps":a.steps,"samples_seen":a.steps*a.batch,
            "validation_samples":48,"initial":initial,"selected":selected,"history":history,
            "beats_global_warp":selected["model_mae"]<selected["global_warp_mae"],
            "synthetic_only":True,"native_runtime_integrated":False}
    (output/"metrics.json").write_text(json.dumps(report,indent=2))
    print(json.dumps(report,indent=2),flush=True)

if __name__=="__main__":
    # Sanity check sign convention on a wrapped horizontal translation.
    torch.manual_seed(4)
    img=torch.rand(1,3,48,96)
    assert estimate_global(img,torch.roll(img,3,-1))[0,0,0,0].item()==-3
    main()
