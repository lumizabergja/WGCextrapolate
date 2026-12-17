import cv2, numpy as np, torch
from torch import nn
from torch.nn import functional as F
from trajectory import prepare, sample

def warp(im,d):
    h,w=im.shape[-2:]
    yy,xx=torch.meshgrid(torch.linspace(-1,1,h,device=im.device,dtype=im.dtype),torch.linspace(-1,1,w,device=im.device,dtype=im.dtype),indexing='ij')
    q=torch.stack((xx,yy),-1)[None]+d.permute(0,2,3,1)*im.new_tensor([2/(w-1),2/(h-1)])
    return F.grid_sample(im,q,align_corners=True,padding_mode='border')

def features(a,b,c,scale=.25):
    e=prepare(a,b,c,scale,'medium'); h,w=e['f'].shape[:2]; g=e['g']; f=e['f']
    prev,cur=[cv2.resize(v,(w,h),interpolation=cv2.INTER_AREA).astype(np.float32)/255 for v in (b,c)]
    photo=np.abs(cur-sample(prev,g+f)).mean(2); raw=np.abs(cur-prev).mean(2)
    norm=max(w/480,0.25)*8
    edge=np.abs(cur-cv2.blur(cur,(3,3))).mean(2)
    local=np.abs(f-cv2.blur(f,(3,3))).mean(2)/norm
    x=np.concatenate([cur,prev,np.clip(f/norm,-4,4),np.clip(e['acc']/norm,-4,4),np.clip((e['cam']-f)/norm,-4,4),np.stack([e['gate'],e['ag'],e['cycle'],photo,raw,edge,local,np.full_like(raw,e['inliers'])],2)],2)
    candidates=np.stack([f,e['robust'],e['robust']*e['gate'][...,None],e['cam']],2)
    m=np.concatenate([candidates.reshape(h,w,8),e['acc'],f,e['cycle'][...,None],photo[...,None]],2)
    return [torch.from_numpy(v.transpose(2,0,1).copy()).float() for v in (x,m)]

class Fusion(nn.Module):
    def __init__(self):
        super().__init__()
        self.net=nn.Sequential(nn.Conv2d(20,24,3,padding=1),nn.LeakyReLU(.1),nn.Conv2d(24,24,3,padding=1),nn.LeakyReLU(.1),nn.Conv2d(24,8,1))
        nn.init.zeros_(self.net[-1].weight);nn.init.zeros_(self.net[-1].bias)
        with torch.no_grad():self.net[-1].bias.copy_(torch.tensor([2.,0.,-1.,-2.,-3.,0.,0.,-6.]))
    def estimate(self,x,m):
        z=self.net(x); n,_,h,w=m.shape
        weights=z[:,:4].softmax(1)
        vel=(m[:,:8].reshape(n,4,2,h,w)*weights[:,:,None]).sum(1)
        acc=m[:,8:10]*torch.sigmoid(z[:,4:5])
        residual=.5*max(w/480,.25)*torch.tanh(z[:,5:7])
        repair=torch.sigmoid(z[:,7:8])*(1-m[:,12:13])*(m[:,13:14]/(m[:,13:14]+.03))
        return vel+residual,acc,repair
    def place(self,b,c,m,est,horizon):
        if horizon==0:return c
        vel,acc,repair=est; d=vel*horizon+.5*acc*(horizon+horizon*horizon)
        q=d
        for _ in range(2):q=.25*q+.75*warp(d,q)
        h,w=c.shape[-2:]; sh,sw=q.shape[-2:]
        scale=q.new_tensor([w/sw,h/sh])[None,:,None,None]
        up=lambda v:F.interpolate(v,(h,w),mode='bilinear',align_corners=False)
        latest=warp(c,up(q)*scale)
        old=warp(b,up(q+warp(m[:,10:12],q))*scale)
        alpha=up(warp(repair,q))*min(1.,horizon)
        pred=latest+(old-latest)*alpha
        static=(b==c).flatten(1).all(1) & (m[:,:12]==0).flatten(1).all(1)
        return torch.where(static[:,None,None,None],c,pred).clamp(0,1)
    def forward(self,x,m,b,c,horizon=.5):return self.place(b,c,m,self.estimate(x,m),horizon)

def loss(pred,target,current):
    d=pred-target; active=(target-current).abs().mean(1,keepdim=True)>.02
    mae=(d.abs()*(1+2*active)).mean(); mse=d.square().mean()
    edge=lambda t:(t[:,:,:,1:]-t[:,:,:,:-1],t[:,:,1:,:]-t[:,:,:-1,:])
    ep,et=edge(pred),edge(target)
    grad=sum((a-b).abs().mean() for a,b in zip(ep,et))
    mu=lambda t:F.avg_pool2d(t,5,1,2,count_include_pad=False)
    p,t=mu(pred),mu(target);v=mu(pred*pred)-p*p;u=mu(target*target)-t*t;cov=mu(pred*target)-p*t
    ssim=((2*p*t+.0001)*(2*cov+.0009))/((p*p+t*t+.0001)*(v+u+.0009))
    return mae+.2*mse+.2*grad+.05*(1-ssim.mean())
