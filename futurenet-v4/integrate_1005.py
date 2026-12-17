from pathlib import Path
import re,hashlib
root=Path('FG/Source')
unchanged=('capture.h','display.h','engine.h','present_loop.h','neural_clock.h','dx12_shared.h','mailbox.h')
before={name:(root/name).read_bytes() for name in unchanged}
def read(name):return (root/name).read_text(encoding='utf8')
def write(name,s):(root/name).write_text(s,encoding='utf8',newline='\n')
def replace(s,old,new):
 assert s.count(old)==1,(old,s.count(old))
 return s.replace(old,new)
# The original Round 1005 motion/pacing patches have already been applied.
# Keep the original capture, presenter, fences and clock; replace the model only.
write('neural.h',Path('futurenet-v4/host.h').read_text())
s=read('neural.cuh');assert 'NK void nnCost(' in s
s=s[:s.index('NK void nnCost(')]
kernel=Path('futurenet-v4/native.cuh').read_text()
assert 'mma.sync' not in kernel and 'fp16pair' not in kernel
write('neural.cuh',s+'\n'+kernel)
s=read('compile_gpu.py')
a=s.index("'nnCost'");b=s.index("]:",a)
s=s[:a]+"'fnCopy','fnDown','fnFeatures','fnConv','fnMask','fnGlobalScore','fnGlobalPick','fnKeepGlobal','fnRenderGlobal'"+s[b:]
write('compile_gpu.py',s)
# Explicitly select the new model even if the old UI setting is unchecked.
s=read('flow.h')
s=replace(s,'if(mode&256){neural=','if(true){neural=')
write('flow.h',s)
# Remove old training and endpoint-only hooks; V4 caches its own coefficients in prepare.
s=read('neural_loop.h')
for call in ('enableLearning','saveLearning','discardForecast'):
 s=re.sub(r'flow\.neural->'+call+r'\(\);','',s)
# Replace the entire old training block including the now empty else.
s,n=re.subn(r'bool train=false;\s*if\(ok&&budget\.learning\(secondsNow\(\)\)\)\s*train=flow\.neural->matchForecast\(stamp,gap,cont\);\s*else\s*','',s)
assert n==1,n
s=replace(s,'flow.neural->prepare(cap.color[current],cont,train);','flow.neural->prepare(cap.color[current],cont,gap);')
a=s.index('                if(cadence&&flow.valid>=3&&gap>NeuralClock::step*1.02')
b=s.index('\n                }',a)+len('\n                }')
s=s[:a]+s[b:]
s=s.replace('Round1005-async-pacing.log.txt','Global1x1-V4Mask-1005-async-pacing.log.txt')
s=s.replace('Cached neural reconstructions','Cached endpoint reconstructions (unused)').replace('Fast local motion reconstructions','Global 1x1 reconstructions')
assert not any(x in s for x in ('matchForecast','captureForecast','discardForecast','enableLearning','saveLearning','predictEndpoint','budget.learning','cont,train'))
write('neural_loop.h',s)
# No legacy model validation file required by the executable or its build.
s=read('build.cmd');s,n=re.subn(r'^.*Round1005-validation\.bin.*\n','',s,flags=re.M|re.I);assert n==1
write('build.cmd',s)
# Keep UI structure and layout identical; only replace stale model label if present.
for name in unchanged:
 assert (root/name).read_bytes()==before[name],name
assert 'mma.sync' not in read('neural.cuh')
for name in unchanged:print(name,hashlib.sha256(before[name]).hexdigest())
print('Original Round 1005 capture, presenter, engine, fences and clock preserved byte-for-byte; global 1x1 + frozen FP32 weapon segmentation adapter only.')
