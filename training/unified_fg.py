"""Single deployable graph, selected game weight bank, independent motion/protection heads.
Inputs retain original trained feature semantics. No hands/arms checkpoint exists yet."""
import json, argparse
from pathlib import Path
import numpy as np, torch
from torch import nn
import torch.nn.functional as F
GAMES=("universal","cs2","lol")
class BankMLP(nn.Module):
    def __init__(self,dims,keys):
        super().__init__()
        self.keys=keys
        self.weights=nn.ParameterList([nn.Parameter(torch.zeros(3,b,a)) for a,b in zip(dims,dims[1:])])
        self.biases=nn.ParameterList([nn.Parameter(torch.zeros(3,b)) for b in dims[1:]])
    def forward(self,x,game):
        for i,(w,b) in enumerate(zip(self.weights,self.biases)):
            # One selected weight matrix per layer, not three expert evaluations.
            ww=torch.index_select(w,0,game).squeeze(0);bb=torch.index_select(b,0,game).squeeze(0)
            x=F.linear(x,ww,bb)
            if i<len(self.weights)-1:x=F.silu(x)
        return x
    def load_expert(self,i,state):
        with torch.no_grad():
            for j,key in enumerate(self.keys):
                self.weights[j][i].copy_(state[key+".weight"]);self.biases[j][i].copy_(state[key+".bias"])
class Unified(nn.Module):
    def __init__(self):
        super().__init__()
        self.motion=BankMLP([22,48,48,6],["0","3","5"])
        self.protection=BankMLP([20,32,24,3],["0","2","4"])
        self.register_buffer("mean",torch.zeros(3,22));self.register_buffer("std",torch.ones(3,22))
        self.register_buffer("scale",torch.ones(3,6));self.register_buffer("threshold",torch.ones(3)*.5)
    def forward(self,motion_features,persistence,protection_features,game):
        def select(x):return torch.index_select(x,0,game).squeeze(0)
        motion=persistence+self.motion((motion_features-select(self.mean))/select(self.std),game)*select(self.scale)
        p=self.protection(protection_features,game).softmax(-1)
        mask=p[:,1:].amax(-1)>=select(self.threshold)
        return motion,p,mask
def load_bank(root):
    m=Unified()
    root=Path(root)
    for i,game in enumerate(GAMES):
        if i==0:
            motion=root/"compact-motion-v4-research"/"motion_v4_candidate.pt"
            protection=root/"native-protection-v2-research"/"native_protection.pt"
        else:
            motion=root/f"focused-{game}-motion"/"best.pt"
            protection=root/f"focused-{game}-protection"/"best.pt"
        a=torch.load(motion,map_location="cpu",weights_only=False);b=torch.load(protection,map_location="cpu",weights_only=False)
        m.motion.load_expert(i,a["state_dict"]);m.protection.load_expert(i,b["state_dict"])
        for k in ("mean","std","scale"):getattr(m,k)[i].copy_(torch.as_tensor(a[k]))
        m.threshold[i]=float(b["threshold"] if "threshold" in b else b["metrics"]["threshold"])
    return m.eval()
def export(m,path):
    m.eval()
    x=torch.zeros(12,22);p=torch.zeros(12,6);h=torch.zeros(64,20);game=torch.zeros(1,dtype=torch.int64)
    torch.onnx.export(m,(x,p,h,game),str(path),opset_version=17,dynamo=False,
        input_names=["motion_features","persistence","protection_features","game_id"],
        output_names=["motion_prediction","protection_probabilities","protection_mask"],
        dynamic_axes={"motion_features":{0:"motion_rows"},"persistence":{0:"motion_rows"},"motion_prediction":{0:"motion_rows"},
                      "protection_features":{0:"pixels"},"protection_probabilities":{0:"pixels"},"protection_mask":{0:"pixels"}})
def check(m,root,onnx_path):
    import onnx,onnxruntime as ort
    onnx.checker.check_model(onnx.load(str(onnx_path)))
    session=ort.InferenceSession(str(onnx_path),providers=["CPUExecutionProvider"])
    torch.manual_seed(7);x=torch.randn(12,22);p=torch.randn(12,6);h=torch.rand(127,20)
    maxerr=0.
    for i,game in enumerate(GAMES):
        g=torch.tensor([i]);root=Path(root)
        a=torch.load(root/("compact-motion-v4-research/motion_v4_candidate.pt" if i==0 else f"focused-{game}-motion/best.pt"),weights_only=False,map_location="cpu")
        b=torch.load(root/("native-protection-v2-research/native_protection.pt" if i==0 else f"focused-{game}-protection/best.pt"),weights_only=False,map_location="cpu")
        ma=nn.Sequential(nn.Linear(22,48),nn.SiLU(),nn.Dropout(.1),nn.Linear(48,48),nn.SiLU(),nn.Linear(48,6)).eval();ma.load_state_dict(a["state_dict"])
        mb=nn.Sequential(nn.Linear(20,32),nn.SiLU(),nn.Linear(32,24),nn.SiLU(),nn.Linear(24,3)).eval();mb.load_state_dict(b["state_dict"])
        with torch.no_grad():
            want=p+ma((x-torch.as_tensor(a["mean"]))/torch.as_tensor(a["std"]))*torch.as_tensor(a["scale"])
            wp=mb(h).softmax(-1);wm=wp[:,1:].amax(-1)>=m.threshold[i]
            pred=m(x,p,h,g)
        actual=session.run(None,dict(motion_features=x.numpy(),persistence=p.numpy(),protection_features=h.numpy(),game_id=g.numpy()))
        for u,v,w in zip(pred[:2],(want,wp),actual[:2]):
            np.testing.assert_allclose(u.numpy(),v.numpy(),atol=2e-5,rtol=2e-5)
            np.testing.assert_allclose(w,v.numpy(),atol=2e-5,rtol=2e-5)
            maxerr=max(maxerr,float(np.max(np.abs(w-v.numpy()))))
        assert torch.equal(pred[2],wm) and np.array_equal(actual[2],wm.numpy())
    return maxerr
if __name__=="__main__":
    ap=argparse.ArgumentParser();ap.add_argument("--artifacts",default="models");ap.add_argument("--out",default="unified-results");args=ap.parse_args()
    out=Path(args.out);out.mkdir(exist_ok=True);m=load_bank(args.artifacts)
    torch.save(m.state_dict(),out/"unified.pt")
    export(m,out/"unified.onnx")
    err=check(m,args.artifacts,out/"unified.onnx")
    report=dict(games=GAMES,available_heads=["motion","HUD/crosshair or cursor"],hands_gun_trained=False,parameters=sum(p.numel() for p in m.parameters()),active_expert_parameters=sum(p.numel() for p in m.parameters())//3,onnx_cpu_equivalence_max_error=err,tensor_rt_gpu_verified=False,fg_integration=False,limitations="One inference graph with game-specific weight banks and separate feature heads, not a new jointly distilled shared backbone. Feature extraction, TensorRT performance, and actual FG integration remain unverified.")
    (out/"report.json").write_text(json.dumps(report,indent=2));print(json.dumps(report,indent=2),flush=True)
