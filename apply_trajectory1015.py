from pathlib import Path
import shutil,re
root=Path('FG/Source')
def edit(name,old,new):
 p=root/name;s=p.read_text();assert s.count(old)==1,(name,old,s.count(old));p.write_text(s.replace(old,new),newline='\n')
p=root/'neural.cuh'
p.write_text(p.read_text()+'\n'+Path('trajectory1015.cuh').read_text(),newline='\n')
shutil.copyfile('trajectory1015_live.h',root/'trajectory1015_live.h')
shutil.copyfile('trajectory1015_test.cpp',root/'trajectory1015_test.cpp')
edit('compile_gpu.py',"'nnNativeScaled','nnHud'","'nnNativeScaled','nnHud','r15Down','r15Match','r15Camera','r15Coeff','r15Place','r15Native'")
edit('flow.h','#include "neural.h"','#include "neural.h"\n#include "trajectory1015_live.h"')
edit('flow.h','std::unique_ptr<Neural> neural;','std::unique_ptr<TrajectoryLive> neural;')
edit('flow.h','std::make_unique<Neural>()','std::make_unique<TrajectoryLive>()')
edit('neural_loop.h','flow.neural->prepare(cap.color[current],cont,train);','flow.neural->prepare(cap.color[current],cont,false,cont&&cadence&&priorGap>0?float(gap/priorGap):0.f);')
p=root/'neural_loop.h';s=p.read_text()
# The old neural endpoint scheduling is redundant: the trajectory coefficients
# are ready at the end of the same analysis event. Keep the presenter unchanged.
start=s.index('                if(cadence&&flow.valid>=3&&gap>NeuralClock::step*1.02')
end=s.index('\n                }',start)+len('\n                }')
assert 'flow.neural->predictEndpoint(1.f)' in s[start:end]
s=s[:start]+'                endpointValid=flow.valid>=2; // trajectory coefficients belong to analysis event'+s[end:]
s=s.replace('Round1005-async-pacing.log.txt','Round1015-fixed-pacing.log.txt').replace('Cached neural reconstructions:','Cached trajectory reconstructions:').replace('Fast local motion reconstructions:','Other trajectory reconstructions:')
assert s.count('flow.neural->renderScaled(')==1
assert 'flow.repack(cap.color[current],ptr)' not in s and '++repeatTotal' not in s and 'clock.follow(' not in s
assert 'while(!pred.ready())' not in s and 'flow.neural->predictEndpoint(' not in s
p.write_text(s,newline='\n')
edit('controls.inl','Round 1005 Replay Learning','Round 1015 CUDA Trajectory') if False else None
p=root/'controls.inl';s=p.read_text();assert s.count('Round 1005 Replay Learning')==2
s=s.replace('Round 1005 Replay Learning','Round 1015 CUDA Trajectory');p.write_text(s,newline='\n')
print('Trajectory port applied: same fixed-clock async presenter, no raw fallback, no learned endpoint, no live learning, new GPU motion only.')
