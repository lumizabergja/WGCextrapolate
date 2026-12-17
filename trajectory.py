import cv2
import numpy as np

cv2.setNumThreads(1)

def grid(w,h):
    return np.stack(np.meshgrid(np.arange(w,dtype=np.float32),np.arange(h,dtype=np.float32)),axis=-1)

def sample(a,q):
    return cv2.remap(a,q,None,cv2.INTER_LINEAR,borderMode=cv2.BORDER_REPLICATE)

def resize_flow(f,w,h):
    a,b=f.shape[:2]
    return cv2.resize(f,(w,h),interpolation=cv2.INTER_LINEAR)*np.array([w/b,h/a],np.float32)

def camera_flow(g,f,weight):
    p=g[::4,::4].reshape(-1,2); v=f[::4,::4].reshape(-1,2); k=weight[::4,::4].ravel()>.25
    if k.sum()<12:return np.zeros_like(f),0.
    cv2.setRNGSeed(1015)
    m,mask=cv2.estimateAffinePartial2D(p[k],(p+v)[k],method=cv2.RANSAC,ransacReprojThreshold=1.,maxIters=1000,confidence=.99,refineIters=5)
    if m is None:return np.zeros_like(f),0.
    return (g@m[:,:2].T+m[:,2]-g).astype(np.float32),float(mask.mean())

def prepare(a,b,c,scale=.5,preset='medium'):
    h,w=c.shape[:2]; sw=max(32,round(w*scale)); sh=max(24,round(h*scale)); g=grid(sw,sh)
    a,b,c=[cv2.resize(x,(sw,sh),interpolation=cv2.INTER_AREA).astype(np.float32)/255 for x in (a,b,c)]
    gray=[cv2.cvtColor(np.rint(x*255).astype(np.uint8),cv2.COLOR_RGB2GRAY) for x in (a,b,c)]
    dis=cv2.DISOpticalFlow_create(cv2.DISOPTICAL_FLOW_PRESET_MEDIUM if preset=='medium' else cv2.DISOPTICAL_FLOW_PRESET_FAST)
    def flow(i,j):return dis.calc(gray[i],gray[j],None)
    f=flow(2,1); rev=flow(1,2); prior=sample(flow(1,0),g+f)
    raw=np.abs(c-b).mean(2); err=np.abs(c-sample(b,g+f)).mean(2)
    cyc=np.linalg.norm(f+sample(rev,g+f),axis=2)
    local=np.abs(f-cv2.blur(f,(3,3))).mean(2)
    region=cv2.dilate(np.maximum(raw,np.abs(b-a).mean(2)),np.ones((5,5),np.uint8))
    conf=np.clip((raw-err)/(raw+.01),-1,1)
    motion=1/(1+np.exp(-(1.5+3*conf)))
    ag=1/(1+np.exp(-np.clip(-2+2*conf-2*local-4*err,-20,20)))
    quiet=1-np.exp(-region/.009); reliable=1/(1+np.exp(np.clip(-5*(raw-err)/(.015+raw),-60,60)))
    gate=quiet+(1-quiet)*reliable*.25
    cycle=np.exp(-cyc/(.5+.12*np.linalg.norm(f,axis=2)))
    cam,inliers=camera_flow(g,f,cycle*motion)
    close=np.exp(-np.linalg.norm(f-cam,axis=2)/1.5)*min(1.,inliers*2)
    robust=f+(cam-f)*(close*(1-cycle)*.65)[...,None]
    acceleration=np.clip(f-prior,-4,4)
    return dict(f=f,robust=robust,acc=acceleration,gate=gate*motion,ag=ag,cycle=cycle,g=g,cam=cam,inliers=inliers)

def predict(c,est,horizon,mode):
    h,w=c.shape[:2]; g=est['g']; f=est['f']; a=est['acc']; gate=est['gate']; ag=est['ag']; cyc=est['cycle']
    if horizon==0:return c.copy()
    if mode=='constant':d=f*horizon
    elif mode=='adaptive':d=(f*horizon+.5*ag[...,None]*a*(horizon+horizon*horizon))*gate[...,None]
    else:
        d=(est['robust']*horizon+.5*ag[...,None]*a*(horizon+horizon*horizon))*gate[...,None]
        if mode=='inverse':d*= (.45+.55*cyc)[...,None]
        elif mode=='inverse_full':pass
        elif mode=='camera':
            d=(est['cam']*horizon*.25+d*.75)
        elif mode=='trajectory':
            d=est['robust']*horizon+.5*ag[...,None]*a*(horizon+horizon*horizon)
        elif mode=='trajectory_camera':
            close=np.exp(-np.linalg.norm(f-est['cam'],axis=2)/.8)*min(1.,est['inliers']*2)
            d=(est['robust']+(est['cam']-est['robust'])*close[...,None])*horizon
        elif mode=='trajectory_noacc':
            d=est['robust']*horizon
        else:raise ValueError(mode)
        q=g.copy()
        for _ in range(5):q=.15*q+.85*(g+sample(d,q))
        d=q-g
    return sample(c,grid(w,h)+resize_flow(d,w,h))

MODES=['constant','adaptive','inverse','inverse_full','camera','trajectory','trajectory_camera','trajectory_noacc']
