import numpy as np
from estimate_depth import fit_reference,device_depth
d=np.linspace(0,10,100,dtype=np.float32).reshape(10,10)
cal=fit_reference(d,1,80)
z=device_depth(d,cal,.1)
assert z.shape==d.shape and z.dtype==np.float32
assert np.isfinite(z).all()
assert np.all(np.diff(z.ravel())>=0)
assert abs(z.min()-.1/80)<1e-6
assert abs(z.max()-.1)<1e-6
assert np.array_equal(z,device_depth(d,cal,.1))
try:fit_reference(np.ones((2,2)),1,80)
except ValueError:pass
else:raise AssertionError("constant disparity accepted")
print("Relative depth calibration and reversed-Z conversion: PASS")
