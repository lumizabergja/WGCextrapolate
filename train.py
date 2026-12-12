"""Fit a bounded least-squares correction for each motion neighborhood."""
from pathlib import Path
import numpy as np

def samples(seed,n,noise,rate):
    rng=np.random.default_rng(seed)
    # Center and four neighbors across a moving rectangular object boundary.
    xy=np.array([[0,0],[-1,0],[1,0],[0,-1],[0,1]])
    offset=rng.uniform(-6,6,(n,1,2))
    size=rng.uniform(.6,6,(n,1,2))
    inside=(abs(xy+offset)<size).all(-1)
    camera=rng.uniform(-8,8,(n,1,2))
    camera[rng.random(n)<.25]=0
    target=camera+inside[:,:,None]*rng.uniform(-7,7,(n,1,2))
    target[rng.random(n)<.1,0]=0 # small static overlays
    target=np.rint(target*32)
    raw=target+rng.normal(0,noise*32,target.shape)
    raw+=(rng.random((n,5,1))<rate)*rng.normal(0,96,target.shape)
    return target[:,0],np.rint(raw)

def features(raw):
    x=raw[:,0]
    adj=raw[:,1:]
    delta=adj.mean(1)-x
    spread=np.ptp(adj,axis=1).sum(1)
    idx=np.minimum(7,abs(delta).sum(1)//16)*8+np.minimum(7,spread//32)
    return x,delta,idx.astype(int)

if __name__=='__main__':
    y,raw=samples(42,300000,.22,.055)
    x,d,i=features(raw)
    a=np.bincount(i,((y-x)*d).sum(1),minlength=64)
    b=np.bincount(i,(d*d).sum(1),minlength=64)
    weights=np.clip(a/(b+1000),0,.85).round(6)
    weights[16:]=0
    weights.reshape(8,8)[:,2:]=0
    Path('weights.h').write_text('static const __device__ __constant__ float gain[64]={'+
        ','.join('%.6ff'%v for v in weights)+'};\n')
    for seed,sigma,rate in [(90,.22,.055),(91,.12,.01),(92,0,0)]:
        y,raw=samples(seed,100000,sigma,rate)
        x,d,i=features(raw)
        out=np.rint(x+d*weights[i,None])
        out[(x==0).all(1)]=0
        same=(np.ptp(raw[:,1:],axis=1)==0).all(1)
        out[same]=x[same]
        match=(raw[:,1:]==x[:,None]).all(2).any(1)
        out[match]=x[match]
        err=lambda z: np.linalg.norm(z-y,axis=1).mean()/32
        print(seed,err(x),err(out))
