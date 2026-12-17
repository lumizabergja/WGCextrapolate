"""Independent half-resolution causal neural motion estimator. PyTorch reference, not a GPU backend."""
import torch
from torch import nn
from torch.nn import functional as F

def warp(im,d):
    h,w=im.shape[-2:]
    yy,xx=torch.meshgrid(torch.linspace(-1,1,h,device=im.device,dtype=im.dtype),torch.linspace(-1,1,w,device=im.device,dtype=im.dtype),indexing='ij')
    q=torch.stack((xx,yy),-1)[None]+d.permute(0,2,3,1)*im.new_tensor([2/max(1,w-1),2/max(1,h-1)])
    return F.grid_sample(im,q,align_corners=True,padding_mode='border')

def resize_flow(f,size):
    h,w=size; sh,sw=f.shape[-2:]
    return F.interpolate(f,size,mode='bilinear',align_corners=False)*f.new_tensor([w/sw,h/sh])[None,:,None,None]

def conv(a,b):
    return nn.Sequential(nn.Conv2d(a,b,3,padding=1),nn.LeakyReLU(.1))

def head(a,b,out):
    m=nn.Sequential(conv(a,b),conv(b,b),nn.Conv2d(b,out,3,padding=1))
    nn.init.zeros_(m[-1].weight);nn.init.zeros_(m[-1].bias)
    return m

def cost(a,b,r):
    a=F.normalize(a,dim=1,eps=1e-5);b=F.normalize(b,dim=1,eps=1e-5)
    h,w=a.shape[-2:];p=F.pad(b,(r,r,r,r),mode='replicate')
    return torch.cat([(a*p[:,:,y:y+h,x:x+w]).sum(1,keepdim=True) for y in range(2*r+1) for x in range(2*r+1)],1)

class Mobile(nn.Module):
    def __init__(self):
        super().__init__()
        self.desc=nn.Sequential(conv(3,12),conv(12,12))
        self.coarse=head(49+24,24,2)
        self.refine=nn.ModuleList([head(9+24+2,20,2),head(9+24+2,20,2),head(24+2+3,16,2)])
        self.future=head(24+2+3,24,5)
        with torch.no_grad():self.future[-1].bias[-1]=-6
    def analyze(self,b,c):
        # The largest learned feature map is precisely half the input dimensions (rounded up).
        h,w=c.shape[-2:];sizes=[(max(4,(h+d-1)//d),max(4,(w+d-1)//d)) for d in (16,8,4,2)]
        flow=None
        for i,size in enumerate(sizes):
            x,y=[F.interpolate(z,size,mode='area') for z in (c,b)]
            a,e=self.desc(x),self.desc(y)
            if i==0:
                corr=cost(a,e,3)
                prob=(corr*12).softmax(1)
                offsets=prob.new_tensor([(xx,yy) for yy in range(-3,4) for xx in range(-3,4)]).T[None,:,:,None,None]
                flow=(prob[:,None]*offsets).sum(2)+self.coarse(torch.cat([a,e,corr],1))
            else:
                flow=resize_flow(flow,size)
                ew=warp(e,flow)
                if i<3:delta=self.refine[i-1](torch.cat([a,ew,flow/8,cost(a,ew,1)],1))
                else:delta=self.refine[i-1](torch.cat([a,ew,flow/8,x-warp(y,flow)],1))
                flow=flow+delta
        z=self.future(torch.cat([a,warp(e,flow),flow/8,x-warp(y,flow)],1))
        velocity=flow+2*torch.tanh(z[:,:2]);quadratic=2*torch.tanh(z[:,2:4]);repair=torch.sigmoid(z[:,4:5])
        return flow,velocity,quadratic,repair
    def displacement(self,est,horizon):
        _,v,a,_=est
        return v*horizon+a*horizon*horizon
    def reconstruct(self,b,c,est,horizon):
        if horizon==0:return c
        f,_,_,alpha=est;d=self.displacement(est,horizon);size=c.shape[-2:]
        current=warp(c,resize_flow(d,size))
        previous=warp(b,resize_flow(d+warp(f,d),size))
        mix=F.interpolate(alpha,size,mode='bilinear',align_corners=False)*min(1.,horizon)
        p=(current+(previous-current)*mix).clamp(0,1)
        static=(b==c).flatten(1).all(1)[:,None,None,None]
        return torch.where(static,c,p)
    def forward(self,b,c,horizon=.5):
        return self.reconstruct(b,c,self.analyze(b,c),horizon)

def loss(model,b,c,t,past,future,pc,fc,horizon):
    est=model.analyze(b,c);p=model.reconstruct(b,c,est,horizon);f=est[0];d=model.displacement(est,horizon)
    past=resize_flow(past,f.shape[-2:]);future=resize_flow(future,d.shape[-2:])
    pc=F.interpolate(pc,f.shape[-2:],mode='bilinear',align_corners=False);fc=F.interpolate(fc,d.shape[-2:],mode='bilinear',align_corners=False)
    flowloss=lambda a,b,w:((a-b).abs()*w).sum()/(2*w.sum().clamp_min(1))
    active=(t-c).abs().mean(1,keepdim=True)>.02
    pix=((p-t).abs()*(1+2*active)).mean()
    grad=((p[:,:,:,1:]-p[:,:,:,:-1])-(t[:,:,:,1:]-t[:,:,:,:-1])).abs().mean()+((p[:,:,1:,:]-p[:,:,:-1,:])-(t[:,:,1:,:]-t[:,:,:-1,:])).abs().mean()
    avg=lambda z:F.avg_pool2d(z,5,1,2,count_include_pad=False)
    a,q=avg(p),avg(t);va=avg(p*p)-a*a;vq=avg(t*t)-q*q;cov=avg(p*t)-a*q
    ss=((2*a*q+.0001)*(2*cov+.0009))/((a*a+q*q+.0001)*(va+vq+.0009))
    quality=pix+.18*grad+.05*(1-ss.mean())
    return quality+.012*flowloss(f,past,pc)+.018*flowloss(d,future,fc),quality.detach()
