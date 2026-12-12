"""V6 reproducible synthetic training. Python 3 + NumPy only."""
import numpy as np
from pathlib import Path
rng=np.random.default_rng(182)
def solve(x,y,reg=.1):
    return np.linalg.solve(x.T@x+reg*np.eye(x.shape[1]),x.T@y)
def dump(name,a):
    return 'FG_TABLE float '+name+'['+str(a.size)+']={'+','.join('%.8ef'%v for v in a.flat)+'};\n'
# Fit temporal motion response. Camera counts are converted to pixels before
# training. Simulate a mix of stationary backgrounds and accelerating layers.
n=160000
old=rng.uniform(-24,24,n)
new=rng.uniform(-16,16,n)
t=rng.uniform(0,1,n)
actual=rng.normal(0,6,n)*(rng.random(n)<.35)
flow=old+actual+rng.normal(0,.38,n)
noise=rng.random(n)<.03
flow[noise]+=rng.normal(0,10,noise.sum())
target=new+t*actual
r=flow-old
X=np.column_stack([new,t*r,t*np.clip(r,-1,1),t*np.clip(r,-6,6),t*np.clip(r,-14,14)])
a=solve(X[:140000],target[:140000])
print('motion held-out MAE (pixels)',np.mean(abs((X@a-target)[140000:])))
out=dump('response',a)
# Shared piecewise-linear kernel generator. A triangular basis is a sum of
# three ReLUs. Optimize all taps jointly on subpixel procedural image patches.
def patches(n):
    freq=rng.uniform(.03,2.95,(n,5))
    phase=rng.uniform(-3.14,3.14,(n,5))
    amp=rng.normal(size=(n,5))/(1+freq)
    edge=rng.uniform(-16,16,(n,1))
    gain=rng.normal(size=(n,1))
    def values(q):
        return ((np.sin(q[:,:,None]*freq[:,None,:]+phase[:,None,:])*amp[:,None,:]).sum(2)
                +gain*np.tanh((q-edge)*4))
    return values
tap=np.arange(-16,17)[None,:]
def features(n):
    f=patches(n)
    x=f(tap)
    pos=rng.uniform(-15,15,(n,1))
    y=f(pos)[:,0]
    z=np.abs(tap-pos)*4
    X=np.column_stack([(x*np.maximum(0,1-abs(z-i))).sum(1) for i in range(17)])
    return X,y
X,y=features(36000)
# DC-preserving constraints and exact identity at integral shifts
A=np.zeros((5,17))
A[range(5),np.arange(5)*4]=1
A=np.vstack([A]+[[(np.maximum(0,1-abs(abs(tap-q)*4-i))).sum() for i in range(17)] for q in (.25,.5)])
b=np.array([1,0,0,0,0,1,1])
w=np.linalg.solve(np.block([[X.T@X+np.eye(17),A.T],[A,np.zeros((7,7))]]),np.r_[X.T@y,b])[:17]
w[::4]=[1,0,0,0,0]
X,y=features(4000)
print('filter held-out RMSE, linear baseline',np.mean((X@w-y)**2)**.5,np.mean((X@np.maximum(0,1-np.arange(17)/4)-y)**2)**.5)
out+=dump('synthesis',w)
# Tiny ReLU network for missing border values. Train on RGB-like one
# dimensional signals. Predict a bounded residual relative to the edge.
def border(n):
    d=rng.uniform(0,16,(n,1))
    f=patches(n)
    x=np.tanh(f(np.arange(5)[None,:])*.55)*.5+.5
    y=np.tanh(f(-d)*.55)*.5+.5
    return np.column_stack([x[:,1:]-x[:,:1],d/16,x[:,0]-.5]),y[:,0]-x[:,0]
X,y=border(70000)
W=rng.normal(size=(6,12))*.8
bias=rng.normal(size=12)*.1
v=rng.normal(size=12)*.1
params=[W,bias,v]
m=[np.zeros_like(p) for p in params]
s=[np.zeros_like(p) for p in params]
for i in range(1,2301):
    j=rng.integers(0,len(X),512)
    x=X[j]; h=np.maximum(0,x@W+bias)
    e=(h@v-y[j])/len(j)
    g=e[:,None]*v*(h>0)
    for k,grad in enumerate((x.T@g,g.sum(0),h.T@e)):
        m[k]=.9*m[k]+.1*grad
        s[k]=.999*s[k]+.001*grad**2
        params[k]-=.004*m[k]/(np.sqrt(s[k])+1e-7)
X,y=border(6000)
est=np.clip(np.maximum(0,X@W+bias)@v,-.12,.12)
print('border held-out residual RMSE, repeat-edge baseline',np.mean((est-y)**2)**.5,np.mean(y*y)**.5)
out+=dump('edgeW',W.T)+dump('edgeB',bias)+dump('edgeV',v)
Path(__file__).with_name('weights.h').write_text(out)
