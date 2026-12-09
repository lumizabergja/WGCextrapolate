"""Experimental uniVIP-B synthesis adapter for completed bidirectional NVOFA flow.
Not connected to the FG native presenter yet. No internal optical-flow inference.
Call with CUDA tensors on one device, after producer synchronization.
"""
import math
import torch
import torch.nn.functional as F

def decode_nvofa(raw, height, width, grid=4):
    """Signed S10.5 vectors in input pixels; shape N,2,ceil(H/grid),ceil(W/grid).
    Both directions must be independently computed; negation is not valid.
    """
    if grid not in (1, 2, 4, 8) or raw.ndim != 4 or raw.shape[1] != 2:
        raise ValueError("invalid NVOFA flow layout")
    if raw.dtype != torch.int16 or raw.shape[-2:] != (math.ceil(height/grid), math.ceil(width/grid)):
        raise ValueError("expected signed S10.5 grid with correct dimensions")
    # Upsample using the grid spacing, then crop partial edge cells.
    flow = F.interpolate(raw.float()/32, scale_factor=grid, mode="bilinear", align_corners=False)
    return flow[..., :height, :width]

def external_synthesis(model, img0, img1, flow01, flow10, t):
    """Use upstream uniVIP-B synthesis network with external pixel-unit flow.
    t=0 previous, t=1 latest, t>1 future. Inputs use upstream BGR convention.
    This distribution shift is experimental and may require fine-tuning.
    """
    if img0.shape != img1.shape or img0.ndim != 4 or img0.shape[1] != 3:
        raise ValueError("expected equal NCHW three-channel frames")
    n, _, h, w = img0.shape
    if not img0.is_cuda or img1.device != img0.device:
        raise ValueError("CUDA input required")
    if not math.isfinite(t) or not 1 < t <= 2:
        raise ValueError("future prediction limited to one real-frame interval")
    for f in (flow01, flow10):
        if f.shape != (n,2,h,w) or f.device != img0.device:
            raise ValueError("flow must match unpadded image in input pixel units")
    levels = max(1, math.ceil(math.log2(w/448)+3))
    divisor = 2**(levels+1)
    ph, pw = math.ceil(h/divisor)*divisor, math.ceil(w/divisor)*divisor
    padding = (0,pw-w,0,ph-h)
    i0 = F.pad(img0,padding,value=.5)
    i1 = F.pad(img1,padding,value=.5)
    full = F.pad(torch.cat((flow01,flow10),1),padding).to(img0.dtype)
    pred = None
    # Retain the original high-resolution skipping schedule. With external
    # flow, the motion-estimation CNN is skipped at every executed level.
    skipped = set(range(max(0,levels-5)-1,0,-1))
    for level in reversed(range(levels)):
        if level in skipped:
            continue
        scale = 2**level
        size = (ph//scale,pw//scale)
        a = i0 if level == 0 else F.interpolate(i0,size=size,mode="bilinear",align_corners=False)
        b = i1 if level == 0 else F.interpolate(i1,size=size,mode="bilinear",align_corners=False)
        # Upstream motion field is at quarter resolution but its values
        # are in pixels of this pyramid level, NOT pixels of its grid.
        f = F.interpolate(full,size=(size[0]//4,size[1]//4),mode="bilinear",align_corners=False)/scale
        features = a.new_zeros((n,64,*f.shape[-2:]))
        if pred is not None:
            pred = F.interpolate(pred,size=size,mode="bilinear",align_corners=False)
        _,_,pred,_ = model.forward_one_lvl(a,b,features,f,pred,time_period=t,skip_me=True)
    return pred[...,:h,:w]

def self_test():
    raw = torch.zeros((1,2,3,4),dtype=torch.int16)
    raw[:,0]=96
    raw[:,1]=-64
    x=decode_nvofa(raw,9,15,4)
    assert x.shape == (1,2,9,15)
    assert torch.all(x[:,0]==3) and torch.all(x[:,1]==-2)
    try:
        decode_nvofa(raw.float(),9,15,4)
    except ValueError:
        pass
    else:
        raise AssertionError("invalid flow accepted")
    print("NVOFA layout and signed fixed-point conversion PASS")

if __name__ == "__main__":
    self_test()
