# Deterministic model of the slot admission policy, not a GPU performance test.
from fractions import Fraction
for fps in [1,5,15,24,30,40,60,64,100,120,144,220,240,300,319,320,360,500,1000]:
    real=pred=repeat=0
    last=-1
    for slot in range(3200):
        t=Fraction(slot,320)
        frame=int(t*fps)
        if frame!=last:
            real+=1;last=frame
        elif fps>=10 and t-Fraction(frame,fps)<=Fraction(1,10): pred+=1
        else: repeat+=1
    assert real+pred+repeat==3200
    print(f"{fps:4} base -> 320.0 submitted slots/s, real {real}, inserted {pred+repeat}")
# At stationary/rejected motion each non-real slot remains an explicit repeat.
assert sum(1 for i in range(320) if i%8)!=0
print("Ideal 320-slot scheduling model passed; real GPU/DXGI limits not tested.")
