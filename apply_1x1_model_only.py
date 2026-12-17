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
 # Keep the original model validity readback for the existing scheduler.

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

# Final cleanup: no old model in the shipping executable or training controls.
(root/'neural.h').write_text('#pragma once\n#include "global_live_host.h"\n',encoding='utf8',newline='\n')
p=root/'neural.cuh';s=p.read_text()
assert 'NK void nnCost(' in s
s=s[:s.index('NK void nnCost(')]
p.write_text(s,encoding='utf8',newline='\n')
p=root/'compile_gpu.py';s=p.read_text()
a=s.index("'nnCost'");b=s.index("'gmFeatures'",a)
s=s[:a]+s[b:]
s=s.replace("'gmLearn'","'gmObserve'")
p.write_text(s,encoding='utf8',newline='\n')
# Remove the weight update and replay buffer themselves, keeping motion history.
p=root/'global_live_math.h';s=p.read_text()
a=s.index('struct Live {');b=s.index(';};',a)+3
s=s[:a]+'struct Live {float coef[8],base[8],recent[4],older[4],gap,oldGap; int history; unsigned invalid;};'+s[b:]
a=s.index('GM_HD void observe(');b=s.index('GM_HD void predict(',a)
s=s[:a]+'''GM_HD void observe(Live& l,const float* state,float dt,bool cont){
 if(!cont||!(dt>=.0005f&&dt<=.1f)||state[4]<.5f){l.history=0;l.gap=l.oldGap=0;l.invalid++;return;}
 if(l.history&&!(dt>=l.gap*.4f&&dt<=l.gap*2.5f))l.history=0;
 for(int k=0;k<4;k++){l.older[k]=l.recent[k];l.recent[k]=state[k];}l.oldGap=l.gap;l.gap=dt;if(l.history<2)l.history++;
}
'''+s[b:]
p.write_text(s,encoding='utf8',newline='\n')
p=root/'global_live.cuh';s=p.read_text()
s=s.replace('void gmLearn(gm::Live* live,const float* state,float dt,int cont,int enable,const gm::Sample* bank,int n){if(!blockIdx.x&&!threadIdx.x)gm::observe(*live,state,dt,cont!=0,enable!=0,bank,n);}','void gmObserve(gm::Live* live,const float* state,float dt,int cont){if(!blockIdx.x&&!threadIdx.x)gm::observe(*live,state,dt,cont!=0);}')
assert 'gmObserve(' in s and 'gmLearn(' not in s
p.write_text(s,encoding='utf8',newline='\n')
p=root/'global_live_host.h';s=p.read_text()
s=s.replace('#include "motion_bank.h"','')
s=s.replace('fit{},learn{},transform{}','fit{},observe{},transform{}')
s=s.replace('get(learn,"gmLearn");','get(observe,"gmObserve");')
s=s.replace('float* snapshot{};int bankCount{};bool online=false;std::wstring learnPath;','float* snapshot{};')
s=s.replace('const gm::Sample* hostBank()const{return game==3?r3::cs_bank:r3::lol_bank;}','')
s=s.replace('bankCount=game==3?r3::cs_count:r3::lol_count;copy(bank,hostBank(),bankCount*sizeof(gm::Sample));','')
s=s.replace('void enableLearning(){}','').replace('void saveLearning(){}','')
s=s.replace('void discardForecast(){} void captureForecast(double,double){} bool matchForecast(double,double,bool){return false;}','')
s=s.replace('bool cont,bool train=false,double gap=0','bool cont,double gap=0').replace('(void)train;','')
s=s.replace('int continuous=seen&&cont,enabled=0;','int continuous=seen&&cont;')
s=s.replace('void* z[]={&live,&state,&dt,&continuous,&enabled,&bank,&bankCount};launch(learn,1,1,z,stream);','void* z[]={&live,&state,&dt,&continuous};launch(observe,1,1,z,stream);')
assert 'bankCount' not in s and 'launch(learn' not in s and 'online' not in s
p.write_text(s,encoding='utf8',newline='\n')
# Strip only the old training operations from the existing scheduling loop.
import re
p=root/'neural_loop.h';s=p.read_text()
s=s.replace('flow.neural->enableLearning();','').replace('flow.neural->saveLearning();','')
s,n=re.subn(r'bool train=false;\s*if\(ok&&budget\.learning\(secondsNow\(\)\)\)\s*train=flow\.neural->matchForecast\(stamp,gap,cont\);\s*else\s*flow\.neural->discardForecast\(\);','',s)
assert n==1,('training block',n)
s=s.replace('flow.neural->discardForecast();','')
s=re.sub(r'if\s*\(budget\.learning\(secondsNow\(\)\)\)\s*flow\.neural->captureForecast\(stamp\+gap,secondsNow\(\)\);','',s)
s=s.replace('flow.neural->prepare(cap.color[current],cont,train,gap)','flow.neural->prepare(cap.color[current],cont,gap)')
s=re.sub(r'Round1005[^"\\]*\.log\.txt','Global1x1-R3-async.log.txt',s,flags=re.I)
assert not any(x in s for x in ('matchForecast','captureForecast','discardForecast','enableLearning','saveLearning','budget.learning','cont,train'))
p.write_text(s,encoding='utf8',newline='\n')
# Remove the legacy checkbox; always select the 1x1 model. No cap changes
# compared to the original default (model selected).
p=root/'controls.inl';s=p.read_text()
s=s.replace('EnableWindow(neuralToggle,!active);','')
s=s.replace('bool nn=neuralToggle&&SendMessageW(neuralToggle,BM_GETCHECK,0,0)==BST_CHECKED;','constexpr bool nn=true;')
s=s.replace('current.mode|(SendMessageW(neuralToggle,BM_GETCHECK,0,0)==BST_CHECKED?256:0)','current.mode|256')
s,n=re.subn(r'^[ \t]*neuralToggle=CreateWindowExW[^\n]*\n','',s,flags=re.M);assert n==1
s=s.replace('||!neuralToggle','')
s=re.sub(r'^[ \t]*SendMessageW\(neuralToggle,BM_SETCHECK[^\n]*\n','',s,flags=re.M)
s=s.replace('case 114:resolve(true);return 0;','')
s=re.sub(r'L"FG V1[^"\n]*"','L"FG V1 Async | 1x1 R3"',s)
assert 'neuralToggle' not in s
p.write_text(s,encoding='utf8',newline='\n')
p=root/'ui.h';s=p.read_text()
s=s.replace(',neuralToggle{}','')
s=s.replace('SendMessageW(neuralToggle,BM_GETCHECK,0,0)==BST_CHECKED','true')
s=re.sub(r'^[ \t]*move\(neuralToggle[^\n]*\n','',s,flags=re.M)
s=s.replace('        box(dc,25,199,462,106,12,surface,line);','        write(dc,L"1x1 R3 | Tensor Core inference",26,160,462,30,Note,muted);\n        box(dc,25,199,462,106,12,surface,line);')
assert 'neuralToggle' not in s
p.write_text(s,encoding='utf8',newline='\n')
p=root/'build.cmd';s=p.read_text()
s=re.sub(r'^.*Round1005-validation\.bin.*\n','',s,flags=re.M|re.I)
p.write_text(s,encoding='utf8',newline='\n')
# Verify the important non-model pipeline files still match the base.
for name in ('capture.h','display.h','engine.h','present_loop.h','neural_clock.h','dx12_shared.h','mailbox.h'):
    assert (root/name).read_bytes()==before[name],name
for name in ('neural.h','neural.cuh','global_live_host.h','global_live.cuh','global_live_math.h','controls.inl','ui.h','neural_loop.h'):
    assert 'round1005' not in (root/name).read_text().lower(),name
print('CLEAN R3 PASS: no Round1005 model, replay updates, learning controls or validation checkpoint in runtime.')


# Minimal protection revision: no new mask buffers, no dilation and no
# extra kernel launches. Evaluate the original frozen HUD/weapon classifier
# and preserve the native crosshair at both source and destination.
p=root/'global_live_host.h';s=p.read_text()
assert s.count('get(detect,"gmDetectTensor");')==1
s=s.replace('get(detect,"gmDetectTensor");','get(detect,"gmDetect");')
assert s.count('launch(detect,(n+63)/64,128,q,stream);')==1
s=s.replace('launch(detect,(n+63)/64,128,q,stream);','launch(detect,(n+127)/128,128,q,stream);')
assert s.count('void* b[]={&color,&stride,&dest,&pitch,&W,&H,&mat,&masks[1]};')==1
s=s.replace('void* b[]={&color,&stride,&dest,&pitch,&W,&H,&mat,&masks[1]};','void* b[]={&color,&stride,&dest,&pitch,&W,&H,&mat,&masks[1],&game};')
p.write_text(s,encoding='utf8',newline='\n')
p=root/'global_live.cuh';s=p.read_text()
old='const float* m,const unsigned char* mask){'
assert s.count(old)==1
s=s.replace(old,'const float* m,const unsigned char* mask,int game){')
old='// Protect at both source and destination; do not drag a HUD/weapon into the background.'
assert s.count(old)==1
s=s.replace(old,'''// Native screen-center guard is independent from the downsampled detector.
__device__ bool gmNativeKeep(const unsigned char* m,int x,int y,int w,int h,int game){
 if(game==3){
  int rx=max(4,(h*12+539)/1080);
  if(abs(2*x-(w-1))<=2*rx&&abs(2*y-(h-1))<=2*rx)return true;
 }
 return gmKeep(m,x,y,w,h);
}
// Protect at both source and destination; do not drag a HUD/weapon into the background.''')
a=s.index('extern "C" __global__ void gmWarp(')
tail=s[a:]
for x,y in [('x','y'),('a','b'),('c','b'),('a','d'),('c','d')]:
 old=f'gmKeep(mask,{x},{y},w,h)'
 assert tail.count(old)==1
 tail=tail.replace(old,f'gmNativeKeep(mask,{x},{y},w,h,game)')
s=s[:a]+tail
p.write_text(s,encoding='utf8',newline='\n')
# Existing scheduler, capture and display remain unchanged; only the
# model's protection calculations differ. Tensor Core motion inference stays.
for name in ('capture.h','display.h','engine.h','present_loop.h','neural_clock.h','dx12_shared.h','mailbox.h'):
 assert (root/name).read_bytes()==before[name],name
print('Minimal protection: original scalar HUD/gun classifier, native crosshair guard, Tensor Core transform; no extra buffers or launches.')
