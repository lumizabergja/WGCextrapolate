# Deterministic, synthetic-only training of two tile confidence logits.
# No game data, no claim of generalization, no pretrained third-party weights.
from pathlib import Path
import math, random, struct, sys
sys.stderr=sys.stdout
rng=random.Random(5060)
def clamp(v): return min(1.,max(0.,v))
def features(r,m,mag):
    mean=sum(r)/5; high=max(r); low=min(r); spread=high-low
    return r+[high,mean,low,spread,sum(m)/4,mag,sum(x>.4 for x in m)/4,
              clamp(r[0]-mean+.5),mean*mean,high*spread,1.]
def sample():
    # Simulated clean, shading-only, occlusion, coherent fast motion,
    # motion-boundary and corrupted-flow cases. Labels are latent scenario classes.
    kind=rng.randrange(6)
    if kind==0: r=[rng.uniform(0,.26) for _ in range(5)];m=[rng.uniform(0,.18) for _ in range(4)]
    elif kind==1: r=[rng.uniform(.18,.85) for _ in range(5)];m=[rng.uniform(0,.23) for _ in range(4)]
    elif kind==2: r=[rng.uniform(.02,.20) if rng.random()<.3 else rng.uniform(.45,1) for _ in range(5)];m=[rng.uniform(.30,1) for _ in range(4)]
    elif kind==3: r=[rng.uniform(0,.35) for _ in range(5)];m=[rng.uniform(0,.24) for _ in range(4)]
    elif kind==4: r=[rng.uniform(0,.28) if rng.random()<.65 else rng.uniform(.42,.95) for _ in range(5)];m=[rng.uniform(0,.25) if rng.random()<.5 else rng.uniform(.45,1) for _ in range(4)]
    else: r=[rng.uniform(.60,1) for _ in range(5)];m=[rng.uniform(.55,1) for _ in range(4)]
    mag=rng.uniform(.4,1) if kind==3 else rng.random()
    return features(r,m,mag),(float(kind in (2,4,5)),float(kind in (4,5)))
def sigmoid(x): return 1/(1+math.exp(-max(-30,min(30,x))))
train=[sample() for _ in range(10000)]
test=[sample() for _ in range(2000)]
weights=[[0.]*16 for _ in range(2)]
for epoch in range(16):
    rng.shuffle(train)
    lr=.035/(1+.15*epoch)
    for x,y in train:
        for w,label in zip(weights,y):
            e=label-sigmoid(sum(a*b for a,b in zip(x,w)))
            for i in range(16): w[i]+=lr*(e*x[i]-.0005*w[i])
for j,w in enumerate(weights):
    quant=[struct.unpack('<e',struct.pack('<e',v))[0] for v in w]
    acc=sum((sum(a*b for a,b in zip(x,quant))>=0)==bool(y[j]) for x,y in test)/len(test)
    print('Synthetic held-out FP16 tile head',j,'accuracy',round(acc,4))
# A[tiles,16] x B[16,16]; only first two output lanes are used.
bits=[struct.unpack('<H',struct.pack('<e',weights[j][i] if j<2 else 0))[0]
      for i in range(16) for j in range(16)]
Path('fg/source/tile_weights.h').write_text('#pragma once\n#include <cstdint>\ninline constexpr uint16_t kTileWeights[256]={\n'+','.join(str(x) for x in bits)+'\n};\n',encoding='utf-8')
