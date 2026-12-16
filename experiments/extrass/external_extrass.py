"""Experimental causal RGB/flow adapter for the third-party ExtraSS baseline.

No official Intel implementation or pretrained checkpoint is included.
Backward flow is current-to-previous displacement in native input pixels.
Flat depth is implicit z=1 and normal=(0,0,1), not estimated scene depth.
"""
import argparse
import importlib.util
import pathlib
import sys
import torch
from torch import nn
import torch.nn.functional as F

UPSTREAM = "6d2d8164b6584b170ec1720fb476b21ffe672d1c"

def load_baseline(root):
    path = pathlib.Path(root) / "src/tbfe/baselines/extrass.py"
    spec = importlib.util.spec_from_file_location("extrass_upstream", path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    # Original gate uses target albedo/normals we do not have. Replace it
    # with a differentiable RGB disagreement gate for retraining.
    def soft_gate(albedo, normal, prediction, fallback, **kwargs):
        p = F.interpolate(prediction, size=fallback.shape[-2:], mode="nearest")
        disagreement = (p-fallback).abs().mean(1, keepdim=True)
        return .15 + .85 * torch.sigmoid((disagreement-.08)*12)
    mod._compute_blend_mask = soft_gate
    return mod.ExtraSSNet()

def warp(rgb, displacement):
    h,w = rgb.shape[-2:]
    x = torch.linspace(-1,1,w,device=rgb.device,dtype=rgb.dtype)
    y = torch.linspace(-1,1,h,device=rgb.device,dtype=rgb.dtype)
    yy,xx = torch.meshgrid(y,x,indexing="ij")
    grid = torch.stack((xx,yy),dim=-1).unsqueeze(0)
    delta = torch.stack((2*displacement[:,0]/max(w-1,1),
                         2*displacement[:,1]/max(h-1,1)),dim=-1)
    return F.grid_sample(rgb,grid+delta,padding_mode="border",align_corners=True)

def dense_flow(global_backward, local_backward, height, width):
    # Optical flow vectors are in full-resolution pixel units, even when
    # stored one vector per 2x2 block. Do not multiply them by two.
    global_map = global_backward.expand(-1,-1,height,width)
    if local_backward is None:
        return global_map
    # Local flow is TOTAL displacement, not a residual. Do not add global
    # a second time. Replace nonfinite flow with global motion.
    local = F.interpolate(local_backward,size=(height,width),mode="bilinear",align_corners=False)
    return torch.where(torch.isfinite(local).all(1,keepdim=True),local,global_map)

def prepare_inputs(previous, current, backward, fraction):
    # Approximate inverse transport for future -> current coordinates.
    # Flat depth does not resolve disocclusions; this is a causal approximation.
    t = fraction.reshape(-1,1,1,1)
    offset = t * backward
    offset = t * warp(backward,offset)
    older_offset = offset + warp(backward,offset)
    a = warp(previous,older_offset)
    b = warp(current,offset)
    fallback = b
    rgb_proxy = b
    normal = torch.cat((torch.zeros_like(b[:,:2]),torch.ones_like(b[:,:1])),1)
    return a,b,fallback,rgb_proxy,normal

class ExternalExtraSS(nn.Module):
    def __init__(self,root):
        super().__init__()
        self.net = load_baseline(root)
    def forward(self,previous,current,backward,fraction):
        args = prepare_inputs(previous,current,backward,fraction)
        return self.net(*args).pred_color.clamp(0,1)

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--upstream",required=True)
    p.add_argument("--checkpoint",required=True)
    p.add_argument("--output",default="extrass_external.onnx")
    p.add_argument("--height",type=int,default=144)
    p.add_argument("--width",type=int,default=256)
    args=p.parse_args()
    # The original decoder expects a compatible half-resolution pyramid:
    # H/2 + 8 and W/2 must be divisible by 16.
    if (args.height//2+8)%16 or (args.width//2)%16 or args.height%2 or args.width%2:
        p.error("choose dimensions such as 144x256 or 112x256")
    model=ExternalExtraSS(args.upstream).eval()
    model.load_state_dict(torch.load(args.checkpoint,map_location="cpu",weights_only=True),strict=True)
    rgb=torch.zeros(1,3,args.height,args.width)
    flow=torch.zeros(1,2,args.height,args.width)
    t=torch.tensor([.5])
    torch.onnx.export(model,(rgb,rgb,flow,t),args.output,opset_version=18,
                      input_names=["previous","current","backward","fraction"],
                      output_names=["prediction"],dynamo=False)
    print("Exported checkpoint-backed model:",args.output)

if __name__=="__main__":
    main()
