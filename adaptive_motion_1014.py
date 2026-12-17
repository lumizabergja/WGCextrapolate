import torch
from torch import nn
from torch.nn import functional as F

def warp(im,d):
    n,c,h,w=im.shape
    yy,xx=torch.meshgrid(torch.linspace(-1,1,h,device=im.device,dtype=im.dtype),torch.linspace(-1,1,w,device=im.device,dtype=im.dtype),indexing='ij')
    g=torch.stack((xx,yy),-1).unsqueeze(0)+d.permute(0,2,3,1)*im.new_tensor([2/(w-1),2/(h-1)])
    return F.grid_sample(im,g,mode='bilinear',padding_mode='border',align_corners=True)

class MotionNet(nn.Module):
    def __init__(self, mode=1):
        super().__init__()
        self.mode=mode
        self.net=nn.Sequential(nn.Conv2d(22,24,3,padding=1),nn.LeakyReLU(.1),nn.Conv2d(24,24,3,padding=1),nn.LeakyReLU(.1),nn.Conv2d(24,6,3,padding=1))
        nn.init.zeros_(self.net[-1].weight);nn.init.zeros_(self.net[-1].bias)
    def estimate(self,x,f):
        c,b,a=x[:,:3],x[:,3:6],x[:,6:9]
        prior=x[:,11:13]*8
        past_error=(c-warp(b,f)).abs().mean(1,keepdim=True)
        raw_error=(c-b).abs().mean(1,keepdim=True)
        old_error=(b-a).abs().mean(1,keepdim=True)
        diff=(f-prior).square().sum(1,keepdim=True).sqrt()
        local=(f-F.avg_pool2d(f,3,1,1,count_include_pad=False)).abs().mean(1,keepdim=True)
        edge=(c-F.avg_pool2d(c,3,1,1,count_include_pad=False)).abs().mean(1,keepdim=True)
        speed=f.square().sum(1,keepdim=True).sqrt()
        activity=torch.maximum(raw_error,old_error)
        region=F.max_pool2d(activity,5,1,2)
        half_error=(c-warp(b,.5*f)).abs().mean(1,keepdim=True)
        features=torch.cat([x[:,:13],past_error,raw_error,old_error,(diff/8).clamp(0,2),(local/8).clamp(0,2),edge,(speed/8).clamp(0,2),region,half_error],1)
        z=self.net(features)
        confidence=((raw_error-past_error)/(raw_error+.01)).clamp(-1,1)
        motion=torch.sigmoid(1.5+3*confidence+z[:,:1])
        accel=torch.sigmoid(-2+2*confidence-2*local-4*past_error+z[:,1:2])
        correction=.75*torch.tanh(z[:,2:4])
        analytic=(f-prior).clamp(-4,4)
        # Soft evidence from both past intervals. Limit displacement only in low-change regions.
        quiet=(1-torch.exp(-region/.009)).clamp(0,1)
        reliable=torch.sigmoid(5*(raw_error-past_error)/(.015+raw_error))
        gate=(quiet+(1-quiet)*reliable*.25).clamp(0,1)
        if self.mode==0:gate=torch.ones_like(gate)
        motion=motion*gate
        # Older-frame repair only near an uncertain motion boundary; never replace all pixels.
        repair=torch.sigmoid(-5+z[:,4:5])*(past_error/(past_error+.025))*(local/(local+.35))*gate
        if self.mode!=2:repair=repair*0
        return motion,accel,correction,analytic,repair,gate
    def place(self,x,f,estimate,h):
        motion,accel,correction,analytic,repair,gate=estimate
        d=motion*((f+correction)*h+.5*accel*analytic*(h+h*h))
        latest=warp(x[:,:3],d)
        # Source coordinates outside the image are not invented; preserve nearest valid sample.
        prev=warp(x[:,3:6],d+warp(f,d))
        alpha=repair*h.clamp(0,1)
        pred=(latest*(1-alpha)+prev*alpha).clamp(0,1)
        activity=(x[:,:3]-x[:,3:6]).abs().amax(1,keepdim=True)+(x[:,3:6]-x[:,6:9]).abs().amax(1,keepdim=True)+x[:,9:13].abs().amax(1,keepdim=True)+f.abs().amax(1,keepdim=True)
        static=F.max_pool2d(activity,3,1,1)==0
        pred=torch.where(static | (h==0),x[:,:3],pred)
        return pred,correction
    def forward(self,x,f):return self.place(x,f,self.estimate(x,f),x[:,13:14])
