import os
import torch
from external_extrass import warp, dense_flow, prepare_inputs, ExternalExtraSS

def test_flow_units_and_sign():
    rgb=torch.arange(64,dtype=torch.float32).reshape(1,1,8,8).repeat(1,3,1,1)/64
    g=torch.tensor([1.,0.]).reshape(1,2,1,1)
    local=g.expand(1,2,4,4).clone()
    flow=dense_flow(g,local,8,8)
    assert torch.equal(flow,g.expand_as(flow))
    shifted=warp(rgb,flow)
    torch.testing.assert_close(shifted[:,:,:,:-1],rgb[:,:,:,1:])
    local[:]=float("nan")
    torch.testing.assert_close(dense_flow(g,local,8,8),flow)

def test_flat_geometry_and_zero_motion():
    rgb=torch.rand(1,3,16,16)
    flow=torch.zeros(1,2,16,16)
    a,b,f,albedo,normal=prepare_inputs(rgb,rgb,flow,torch.tensor([.5]))
    for image in (a,b,f,albedo):
        torch.testing.assert_close(image,rgb,atol=1e-6,rtol=1e-5)
    assert normal[:,:2].count_nonzero()==0
    assert torch.all(normal[:,2]==1)

def test_model_and_backward():
    root=os.environ["EXTRASS_UPSTREAM"]
    model=ExternalExtraSS(root)
    p=torch.rand(1,3,48,64)
    c=torch.rand_like(p)
    f=torch.zeros(1,2,48,64)
    t=torch.tensor([.5])
    out=model(p,c,f,t)
    assert out.shape==c.shape
    assert torch.isfinite(out).all()
    out.mean().backward()
    assert any(x.grad is not None and torch.isfinite(x.grad).all() for x in model.parameters())

if __name__=="__main__":
    test_flow_units_and_sign()
    test_flat_geometry_and_zero_motion()
    test_model_and_backward()
    print("External ExtraSS smoke tests passed")
