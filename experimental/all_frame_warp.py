"""Experimental late warp for both real and synthetic RGB frames.
Camera poses are camera-to-world rotations. Camera axes: x right, y down,
z forward. No input injection, no neural inference, no live FG integration.
"""
import torch
import torch.nn.functional as F


def warp(source, latest_real, source_pose, target_pose, intrinsics, protected):
    """NCHW images, N33 poses, N4 fx/fy/cx/cy in pixel-center coordinates.
    protected: N1HW bool mask of screen-space HUD/weapon pixels.
    Source pose must be the actual reference pose of this image, including
    the camera component already embedded in an extrapolated frame.
    """
    n, c, h, w = source.shape
    if latest_real.shape != source.shape or protected.shape != (n,1,h,w):
        raise ValueError('image or mask shape mismatch')
    if source_pose.shape != (n,3,3) or target_pose.shape != (n,3,3) or intrinsics.shape != (n,4):
        raise ValueError('pose or intrinsics shape mismatch')
    y,x = torch.meshgrid(torch.arange(h,device=source.device,dtype=torch.float32),
                         torch.arange(w,device=source.device,dtype=torch.float32),indexing='ij')
    fx,fy,cx,cy = (v[:,None,None] for v in intrinsics.float().unbind(1))
    rays = torch.stack(((x-cx)/fx,(y-cy)/fy,torch.ones_like((x-cx)/fx)),dim=-1)
    relative = source_pose.float().transpose(1,2) @ target_pose.float()
    q = torch.einsum('nij,nhwj->nhwi',relative,rays)
    z = q[...,2]
    sx = fx*q[...,0]/z.clamp_min(1e-6)+cx
    sy = fy*q[...,1]/z.clamp_min(1e-6)+cy
    valid = (z>1e-6)&(sx>=0)&(sx<=w-1)&(sy>=0)&(sy<=h-1)
    grid = torch.stack((2*(sx+.5)/w-1,2*(sy+.5)/h-1),dim=-1)
    grid = torch.where(valid[...,None],grid,torch.zeros_like(grid))
    sampled_mask = F.grid_sample(protected.float(),grid,align_corners=False)
    allowed = valid[:,None]&~protected.bool()&(sampled_mask<=1e-6)
    sampled = F.grid_sample(source.float(),grid,align_corners=False).to(source.dtype)
    return torch.where(allowed,sampled,latest_real)


def self_test():
    import math
    def pose(angle):
        a=math.radians(angle); c,s=math.cos(a),math.sin(a)
        return torch.tensor([[[c,0,s],[0,1,0],[-s,0,c]]],dtype=torch.float32)
    h,w=32,48
    real=torch.zeros(1,3,h,w); fake=torch.ones_like(real)*.75
    fake[:,:,10:20,18:30]=.25
    mask=torch.zeros(1,1,h,w,dtype=torch.bool); mask[:,:,15:17,23:25]=True
    k=torch.tensor([[35.,35.,(w-1)/2,(h-1)/2]])
    same=warp(fake,real,pose(12),pose(12),k,mask)
    assert torch.allclose(same[~mask.expand_as(same)],fake[~mask.expand_as(fake)],atol=1e-5)
    assert torch.equal(same[mask.expand_as(same)],real[mask.expand_as(real)])
    moved=warp(fake,real,pose(12),pose(16),k,mask)
    assert not torch.allclose(moved,same)
    assert torch.equal(moved[mask.expand_as(moved)],real[mask.expand_as(real)])
    relative=warp(fake,real,pose(0),pose(4),k,mask)
    assert torch.allclose(relative,moved,atol=1e-5)
    assert torch.isfinite(moved).all()
    print('PASS: identity, synthetic frame retained, late warp, relative pose, protected pixels')

if __name__=='__main__':
    self_test()
