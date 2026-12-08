from types import SimpleNamespace
import numpy as np
from live_da3_worker import convert
w=h=64
depth=np.full((2,h,w),2.,dtype=np.float32)
depth[:,:,w//2:]=5.
e=np.zeros((2,3,4),dtype=np.float32)
e[:,:,:3]=np.eye(3)
e[0,0,3]=.1
k=np.array([[[48,0,31.5],[0,48,31.5],[0,0,1]]]*2,dtype=np.float32)
z,mv,m=convert(SimpleNamespace(depth=depth,extrinsics=e,intrinsics=k),w,h)
z=np.frombuffer(z,dtype="<f4").reshape(h,w)
mv=np.frombuffer(mv,dtype="<f2").reshape(h,w,2)
assert z[0,5]<z[0,50] and np.isfinite(z).all()
assert abs(float(mv[5,5,0])-2.4)<.01 and abs(float(mv[5,50,0])-.96)<.01
assert len(m)==128
print("PASS: nonflat depth, per-pixel camera-derived motion, projection matrices")
