# Ideal scheduling policy test (not a GPU performance benchmark).
from fractions import Fraction
for fps in [1,5,15,24,30,40,60,64,100,120,144,220,240,300,319,320,360,500,1000]:
    real=generated=0
    last=-1
    for slot in range(3200):
        t=Fraction(slot,320)
        frame=int(t*fps)
        if frame!=last:
            real+=1;last=frame
        else:
            age=t-Fraction(frame,fps)
            raw=max(Fraction(1,2560),age)*fps
            horizon=raw if raw<=1 else 1+(raw-1)/(1+2*(raw-1))
            assert 0<horizon<Fraction(3,2)
            generated+=1
    assert real+generated==3200
    print(f"{fps:4} base -> 320.0 ideal slots/s, real {real}, synthesized {generated}, explicit repeats 0")
from pathlib import Path
s=Path("algorithm-only/fixed320.h").read_text()
assert s.count("flow.generate(cap.color[current],ptr,amount);")==1
assert "flow.launch(flow.align,args)" not in s
assert "if(amount>0)" not in s
print("Continuous synthesis scheduling policy passed. Pixel uniqueness and GPU throughput not tested.")
