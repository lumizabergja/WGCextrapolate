"""Apply only a frozen R3 model adapter to the original V1 Async source."""
from pathlib import Path
import hashlib, zipfile, shutil
root=Path('FG/Source')
archive=Path('FG-V1-Global1x1-R3-Async320-LiveLearning-Source.zip')
assert hashlib.sha256(archive.read_bytes()).hexdigest()=='18207f8b5738118895dd3d351dddf436b519a01176d8b209db6ebfe63db7b4db'
before={p.name:p.read_bytes() for p in root.iterdir() if p.is_file()}
def edit(name,old,new):
    p=root/name;s=p.read_text(encoding='utf8')
    assert s.count(old)==1,(name,old,s.count(old))
    p.write_text(s.replace(old,new),encoding='utf8',newline='\n')
with zipfile.ZipFile(archive) as z:
    assert z.testzip() is None
    for name in ('global_live_host.h','global_live_math.h','global_live.cuh','round3_model.h','motion_bank.h'):
        (root/name).write_bytes(z.read('Exact-Branch-Overlay/'+name))
# Only model-specific CUDA arithmetic is changed. Keep scalar patch matching,
# reconstruction, frozen weights, HUD/gun model and all original frame pacing.
s=Path('global_tensor.cuh').read_text()
s=s[:s.index('// Identical original 5x5 SAD metric')]
s=s.replace('const gm::Live* live,gm::Coefficients active,float t','const gm::Live* live,float t').replace('active.v[','live->coef[')
assert 'gm::Coefficients' not in s and 'active.v' not in s
(root/'global_tensor.cuh').write_text(s,encoding='utf8',newline='\n')
p=root/'neural.h'
s=p.read_text(encoding='utf8')
p.write_text('#pragma once\n#ifndef CPU_TEST\n#include "global_live_host.h"\n#else\n'+s+'\n#endif\n',encoding='utf8',newline='\n')
# Preserve exact legacy public API, including the original endpoint event
# calls and learning hooks. The frozen 1x1 model has no cached endpoint.
p=root/'global_live_host.h';s=p.read_text(encoding='utf8')
a=s.index('    void enableLearning(){');b=s.index('    // Legacy endpoint hooks',a)
s=s[:a]+'    void enableLearning(){}\n'+s[b:]
a=s.index('    void saveLearning(){');b=s.index('    ~Neural()',a)
s=s[:a]+'    void saveLearning(){}\n'+s[b:]
s=s.replace('get(detect,"gmDetect");','get(detect,"gmDetectTensor");').replace('get(transform,"gmTransform");','get(transform,"gmTransformTensor");')
s=s.replace('launch(detect,(n+127)/128,128,q,stream);','launch(detect,(n+63)/64,128,q,stream);')
s=s.replace('launch(transform,1,1,a,output);','launch(transform,1,32,a,output);')
s=s.replace('enabled=online?1:0','enabled=0')
# No host confidence readback or new gate; leave the original valid counter.
s=s.replace('check(cuMemcpyDtoHAsync(snapshot,state,5*sizeof(float),stream));','')
p.write_text(s,encoding='utf8',newline='\n')
edit('flow.h','neural->init(module,stream,w,h,stride,pitch);','neural->init(module,stream,w,h,stride,pitch,mode);')
edit('neural_loop.h','flow.neural->prepare(cap.color[current],cont,train);','flow.neural->prepare(cap.color[current],cont,train,gap);')
edit('compile_gpu.py',"Path('neural.cuh').read_bytes()", "Path('neural.cuh').read_bytes()+b'\\n'+Path('global_live_math.h').read_bytes()+b'\\n'+Path('global_live.cuh').read_bytes()+b'\\n'+Path('global_tensor.cuh').read_bytes()")
edit('compile_gpu.py',"'nnHud']:","'nnHud','gmFeatures','gmDetect','gmMatch','gmFit','gmLearn','gmTransform','gmWarp','gmDetectTensor','gmTransformTensor']:")
# Byte-for-byte protection of every existing source outside the three adapter
# interfaces and the single model argument in neural_loop.h.
allowed={'neural.h','flow.h','neural_loop.h','compile_gpu.py'}
for name,data in before.items():
    if name not in allowed: assert (root/name).read_bytes()==data,name
old=before['neural_loop.h'].decode('utf8').replace('\r\n','\n')
new=(root/'neural_loop.h').read_text(encoding='utf8')
assert new==old.replace('flow.neural->prepare(cap.color[current],cont,train);','flow.neural->prepare(cap.color[current],cont,train,gap);')
print('MODEL-ONLY PASS: original scheduler (one argument only), clock, capture, display, UI, engine and other files preserved.')
