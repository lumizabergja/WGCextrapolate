"""Head-to-head synthetic 100 -> 320 FPS benchmark.
All methods see identical quantized RGB history and predict the same target.
No future input, no retraining, disjoint procedural scenes from training.
"""
import argparse
import json
import subprocess
import sys
import tempfile
import time
from pathlib import Path
import numpy as np
import onnxruntime as ort
import torch
import torch.nn.functional as F
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"extrass"))
from external_extrass import prepare_inputs
from train_global_synthetic import estimate_global

H,W=144,256

def scene(seed,t):
    g=torch.Generator().manual_seed(seed)
    rand=lambda *s: torch.rand(*s,generator=g)
    ph,pw=H+80,W+80
    bg=.55*F.interpolate(rand(1,3,13,21),(ph,pw),mode="bilinear",align_corners=False)
    bg+=.3*F.interpolate(rand(1,3,44,68),(ph,pw),mode="bilinear",align_corners=False)
    bg+=.15*rand(1,3,ph,pw)
    yy,xx=torch.meshgrid(torch.arange(H).float(),torch.arange(W).float(),indexing="ij")
    vx,vy=(rand(2)*2-1)*torch.tensor([9.,6.])
    ax,ay=(rand(2)*2-1)*torch.tensor([1.,.7])
    count=4
    centers=rand(count,2)*torch.tensor([W*.7,H*.7])+torch.tensor([W*.15,H*.15])
    speed=(rand(count,2)*2-1)*torch.tensor([7.,5.])
    sizes=rand(count,2)*torch.tensor([25.,18.])+torch.tensor([6.,4.])
    colors=.1+.8*rand(count,3)
    hud=seed%3!=0
    def render(q):
        dx=vx*q+.5*ax*q*q;dy=vy*q+.5*ay*q*q
        grid=torch.stack((2*(xx+40-dx)/(pw-1)-1,2*(yy+40-dy)/(ph-1)-1),-1)[None]
        out=F.grid_sample(bg,grid,align_corners=True,padding_mode="border")[0]
        for k in range(count):
            x=xx-centers[k,0]-q*(speed[k,0]+vx)
            y=yy-centers[k,1]-q*(speed[k,1]+vy)
            # Alternate rectangles and ellipses, with sharp moving edges.
            if k%2: dist=torch.maximum(x.abs()/sizes[k,0],y.abs()/sizes[k,1])
            else: dist=torch.sqrt((x/sizes[k,0])**2+(y/sizes[k,1])**2)
            alpha=((1.08-dist)*12).clamp(0,1)
            detail=.8+.2*torch.cos(.6*x-.25*y)
            out=out*(1-alpha)+alpha*colors[k,:,None,None]*detail
        if hud:
            cross=(((xx-W//2).abs()<=1)&((yy-H//2).abs()<=5))|(((yy-H//2).abs()<=1)&((xx-W//2).abs()<=5))
            bars=((xx<.18*W)&(yy>.89*H)&(yy<.92*H))|((xx>.82*W)&(yy>.07*H)&(yy<.10*H))
            out=torch.where((cross|bars)[None],torch.full_like(out,.92),out)
        return out.clamp(0,1).mul(255).round().div(255).unsqueeze(0)
    return [render(q) for q in (-2.,-1.,0.,t)]

def bgra(x):
    rgb=x[0].permute(1,2,0).mul(255).round().byte().numpy()
    return np.concatenate((rgb[:,:,::-1],np.full((H,W,1),255,np.uint8)),2)

def score(x,y):
    return float(np.abs(x-y).mean())

def main():
    ap=argparse.ArgumentParser()
    ap.add_argument("--round11",required=True)
    ap.add_argument("--onnx",required=True)
    ap.add_argument("--output",required=True)
    ap.add_argument("--samples-per-phase",type=int,default=2)
    a=ap.parse_args()
    torch.set_num_threads(2)
    so=ort.SessionOptions();so.intra_op_num_threads=2;so.inter_op_num_threads=1
    session=ort.InferenceSession(a.onnx,sess_options=so,providers=["CPUExecutionProvider"])
    rows=[]
    with tempfile.TemporaryDirectory() as td:
        inp=Path(td)/"history.bgra";out=Path(td)/"result.bgra"
        # At 100 Hz source / 320 Hz output, phases cycle every 50 ms:
        # 15 nonzero fractions n/16 and one aligned real-frame slot.
        for i in range(1,16):
            t=i/16
            for j in range(a.samples_per_phase):
                old,prev,cur,target=scene(1700000+i*100+j,t)
                flow=estimate_global(prev,cur).expand(-1,-1,H,W).contiguous()
                frac=torch.tensor([t],dtype=torch.float32)
                fallback=prepare_inputs(prev,cur,flow,frac)[2].numpy()
                # ONNX consumes exactly the same estimated global motion.
                start=time.perf_counter()
                extra=session.run(None,{"previous":prev.numpy(),"current":cur.numpy(),"backward":flow.numpy(),"fraction":frac.numpy()})[0]
                extra_ms=(time.perf_counter()-start)*1000
                inp.write_bytes(b"".join(bgra(x).tobytes() for x in (old,prev,cur)))
                if out.exists():out.unlink()
                run=subprocess.run([str(Path(a.round11).resolve()),str(inp),str(out),str(W),str(H),str(t)],capture_output=True,text=True,check=True)
                prep_ms,pred_ms=map(float,run.stdout.strip().split())
                arr=np.fromfile(out,np.uint8).reshape(H,W,4)
                ours=arr[:,:,:3][:,:,::-1].transpose(2,0,1)[None].astype(np.float32)/255
                y=target.numpy()
                assert np.isfinite(extra).all() and extra.shape==y.shape
                row=dict(seed=1700000+i*100+j,fraction=t,
                         round11_mae=score(ours,y),extrass_mae=score(extra,y),
                         global_mae=score(fallback,y),repeat_mae=score(cur.numpy(),y),
                         round11_prepare_cpu_ms=prep_ms,round11_predict_cpu_ms=pred_ms,extrass_predict_cpu_ms=extra_ms)
                rows.append(row)
                print(json.dumps(row),flush=True)
    keys=["round11_mae","extrass_mae","global_mae","repeat_mae"]
    report={"base_fps":100,"target_fps":320,"resolution":[W,H],"samples":len(rows),
        "dataset":"held-out procedural scenes, not gameplay","round12":"unavailable; Round 11 exact archived weights used",
        "mean_mae":{k:float(np.mean([r[k] for r in rows])) for k in keys},
        "per_phase":{str(i/16):{k:float(np.mean([r[k] for r in rows if r["fraction"]==i/16])) for k in keys} for i in range(1,16)},
        "cpu_timings_not_gpu":{k:{"p50":float(np.percentile([r[k] for r in rows],50)),"p95":float(np.percentile([r[k] for r in rows],95))} for k in ("round11_prepare_cpu_ms","round11_predict_cpu_ms","extrass_predict_cpu_ms")},
        "rows":rows}
    Path(a.output).write_text(json.dumps(report,indent=2))
    print("SUMMARY",json.dumps({k:v for k,v in report.items() if k not in ("rows","per_phase")}),flush=True)
if __name__=="__main__":
    main()
