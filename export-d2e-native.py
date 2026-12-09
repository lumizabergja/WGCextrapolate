import sys, os, hashlib
from pathlib import Path
import torch
from torch import nn
class Generator(nn.Module):
    def __init__(self):
        super().__init__()
        self.enc=nn.Sequential(nn.PixelUnshuffle(2),nn.Conv2d(12,24,3,padding=1),nn.SiLU(),nn.Conv2d(24,24,3,padding=1),nn.SiLU())
        self.action=nn.Sequential(nn.Linear(3,32),nn.SiLU(),nn.Linear(32,48))
        self.decode=nn.Sequential(nn.Conv2d(24,32,3,padding=1),nn.SiLU(),nn.Conv2d(32,24,3,padding=2,dilation=2),nn.SiLU(),nn.Conv2d(24,12,3,padding=1),nn.PixelShuffle(2))
    def forward(self,rgb,action):
        cache=self.enc(rgb);scale,bias=self.action(action).chunk(2,1)
        return (rgb+self.decode(cache*(1+scale[:,:,None,None])+bias[:,:,None,None])).clamp(0,1)
def main():
    p=Path(sys.argv[1]);o=Path(sys.argv[2]);sd=torch.load(p,map_location='cpu',weights_only=True)
    m=Generator();m.load_state_dict(sd,strict=True);m.eval()
    keys=['enc.1.weight','enc.1.bias','enc.3.weight','enc.3.bias','action.0.weight','action.0.bias','action.2.weight','action.2.bias','decode.0.weight','decode.0.bias','decode.2.weight','decode.2.bias','decode.4.weight','decode.4.bias']
    offsets=[0,2592,2616,7800,7824,7920,7952,9488,9536,16448,16480,23392,23416,26008]
    z=[]
    for k,offset in zip(keys,offsets):
        assert sum(t.numel() for t in z)==offset
        t=sd[k].detach().float().contiguous().view(-1);assert torch.isfinite(t).all();z.append(t)
    blob=torch.cat(z);assert blob.numel()==26020
    import struct
    raw=struct.pack('<26020f', *blob.tolist())
    assert len(raw)==104080
    tmp=o.with_suffix(o.suffix+'.tmp');tmp.write_bytes(raw);os.replace(tmp,o)
    with torch.inference_mode():
        x=torch.rand(1,3,64,96);a=torch.tensor([[.1,-.1,.5]])
        y=m(x,a);assert y.shape==x.shape and torch.isfinite(y).all()
    print('Checkpoint SHA256',hashlib.sha256(p.read_bytes()).hexdigest())
    print('Export SHA256',hashlib.sha256(raw).hexdigest(),'26020 finite FP32 weights')
if __name__=='__main__':main()
