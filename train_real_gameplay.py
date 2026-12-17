import base64, hashlib, io, json, pathlib, struct, subprocess, zipfile
import numpy as np
root=pathlib.Path.cwd()
work=root/'gameplay-training';work.mkdir(exist_ok=True)
out=root/'gameplay-results';out.mkdir(exist_ok=True)
seed=1009
rng=np.random.default_rng(seed)
archive=base64.b64decode((root/'FG-V1-Round1005-CI.txt').read_text())
assert hashlib.sha256(archive).hexdigest()=='df276ae904c3553310278a1d6914f0477004a6f4331849bec12adc0573700358'
zipfile.ZipFile(io.BytesIO(archive)).extractall(work)
src=work/'FG'/'Source'
starting=base64.b64decode('AQAFEI/CdT2PwnW9AItzvY/Cdb00VtA5lGGHOoRMjTqPwnU92RozvY/Cdb2PwnW97MJXu/xDn7vPgPS7j8J1PbNEQD0xD3S9VkByvcaq2LwMDg+9W4TbvI/CdT2Aal89FfBxvQMMcL1EA428BLcOvez0x7s6xXQ9eXpnvTc3bb2PwnW9zQdxun/KOLuefSu7j8J1PdDduLwyFXS9j8J1vR4WkjsWfPM7wN8MPMM9dT1nU1A9QpJyvQwtcr12wCg9iSklPRYNMD3Tr3U9m4lgPWc8cr2L1m+9yztFPVt4Tj0CL1U9')
assert len(starting)==228 and struct.unpack('<I',starting[:4])[0]==0x10050001
previous=np.frombuffer(starting[4:],'<f4').copy().reshape(8,7)
zero=np.zeros_like(previous)
w0=zero.copy()
extract=r'''
#define main original_parity_main
#include "neural_test.cpp"
#undef main
int main(int argc,char** argv){
 if(argc!=3)return 2;
 ifstream in(argv[1],ios::binary);ofstream out(argv[2],ios::binary);
 constexpr int w=64,h=48,n=w*h;Neural model;model.init(0,0,w,h,w,w);
 vector<unsigned char> rgb(n*3);vector<uchar4> color(n),dst(n);vector<float> q(n*19);float horizon;int samples=0;
 while(in.read((char*)&horizon,4)){
  for(int k=0;k<3;k++){if(!in.read((char*)rgb.data(),rgb.size()))return 3;
   for(int i=0;i<n;i++)color[i]=make_uchar4(rgb[3*i+2],rgb[3*i+1],rgb[3*i],255);
   model.prepare((uintptr_t)color.data(),k>0);}
  model.generate((uintptr_t)color.data(),(uintptr_t)dst.data(),horizon);
  blockDim.x=1;threadIdx.x=0;for(int i=0;i<n;i++){blockIdx.x=i;nnLearnCache((float*)model.combined,(float*)model.images,(float*)model.buf[0],q.data(),w,h);}
  if(!in.read((char*)rgb.data(),rgb.size()))return 4;
  out.write((char*)q.data(),q.size()*4);out.write((char*)rgb.data(),rgb.size());++samples;
 }cout<<"Extracted "<<samples<<" exact network feature sets\n";return !out;
}
'''
(src/'gameplay_extract.cpp').write_text(extract)
exe=src/'gameplay_extract'
subprocess.run(['g++','-O3','-std=c++20',str(src/'gameplay_extract.cpp'),'-o',str(exe)],check=True)
sources=[
 ('Anarch','https://upload.wikimedia.org/wikipedia/commons/2/2b/Anarch_Level_1_%28RTA%2C_27.584%29.webm','Martin Bitz','CC0 1.0','https://commons.wikimedia.org/wiki/File:Anarch_Level_1_(RTA,_27.584).webm'),
 ('0AD','https://upload.wikimedia.org/wikipedia/commons/1/13/Gameplay_0_A.D._Alpha_26_Han_in_Tarimbecken_20221002_Teil_3_von_3.webm','PantheraLeo1359531; Wildfire Games','CC BY-SA 3.0 / GPLv2','https://commons.wikimedia.org/wiki/File:Gameplay_0_A.D._Alpha_26_Han_in_Tarimbecken_20221002_Teil_3_von_3.webm'),
 ('Freedoom','https://upload.wikimedia.org/wikipedia/commons/3/3e/Freedoom_-_Short_gameplay.webm','CapoFantasma97; Freedoom developers','CC BY-SA 4.0','https://commons.wikimedia.org/wiki/File:Freedoom_-_Short_gameplay.webm')]
# Public CC BY 4.0 VR gameplay; select only original 120 FPS video entries.
# Skip gated data, oversized archives, and lower-rate variants.
try:
 z=json.loads(subprocess.check_output(['curl','-fsSL','--retry','1','--connect-timeout','10','--max-time','35','https://zenodo.org/api/records/15827442']))
 print('Zenodo available files:',[(f.get('key'),f.get('size')) for f in z.get('files',[])],flush=True)
 chosen=[f for f in z.get('files',[]) if f.get('size',0)<=2500000000 and f.get('key','').lower().endswith(('.mp4','.mkv','.webm','.h264','.264')) and '120' in f.get('key','')]
 for i,f in enumerate(chosen[:4]):
  sources.insert(i,('BudgetCuts-'+str(i),f['links'].get('content',f['links'].get('self')),'Costas Michaelides; Boris Bellalta','CC BY 4.0','https://doi.org/10.5281/zenodo.15827442'))
except Exception as e:print('Zenodo 120 FPS source discovery unavailable:',str(e),flush=True)
videos={};meta={}
from fractions import Fraction
for name,url,author,license,page in sources:
 try:
  p=work/(name+('.h264' if url.lower().endswith(('.h264','.264')) else '.video'))
  subprocess.run(['curl','--fail','--location','--retry','1','--connect-timeout','15','--max-time','240','--max-filesize','2500000000','--user-agent','FGGameplayResearch/1.0 (research video analysis)','-o',str(p),url],check=True)
  info=json.loads(subprocess.check_output(['ffprobe','-v','error','-select_streams','v:0','-show_entries','stream=avg_frame_rate,width,height,r_frame_rate','-of','json',str(p)]))['streams'][0]
  fps=float(Fraction(info['avg_frame_rate'])) if info['avg_frame_rate']!='0/0' else float(Fraction(info['r_frame_rate']))
  if p.suffix=='.h264' and name.startswith('BudgetCuts'):fps=120.0
  if fps<59:raise ValueError('encoded FPS below 59: '+str(fps))
  cmd=['ffmpeg','-v','error']
  if p.suffix=='.h264':cmd+=['-r','120']
  cmd+=['-i',str(p),'-map','0:v:0','-vf','scale=64:48:flags=area','-fps_mode','passthrough','-pix_fmt','rgb24','-f','rawvideo','-']
  frames=np.frombuffer(subprocess.check_output(cmd),np.uint8).reshape(-1,3072,3)
  if len(frames)<1000:raise ValueError('insufficient decoded frames')
  diff=np.abs(np.diff(frames.astype(np.int16),axis=0)).mean(axis=(1,2))
  distinct=float(np.mean(diff>0.05))
  if distinct<.65:raise ValueError('too many near-duplicate frames: '+str(distinct))
  digest=hashlib.sha256()
  with p.open('rb') as stream:
   for block in iter(lambda:stream.read(1024*1024),b''):digest.update(block)
  videos[name]=frames
  meta[name]={'fps':fps,'decoded_frames':len(frames),'near_distinct_fraction':distinct,'width':info['width'],'height':info['height'],'sha256':digest.hexdigest(),'author':author,'license':license,'source':page}
  print(name,meta[name],flush=True)
  p.unlink()
 except Exception as e:print('Skipping',name,str(e),flush=True)
assert len(videos)>=2 and any(k!='Freedoom' for k in videos),'Need two usable recordings at >=59 FPS, including new footage'

def sequences(name,lo,hi,count,label):
 f=videos[name];start=int(len(f)*lo);end=int(len(f)*hi)
 stride_in=max(2,round(meta[name]['fps']/60))
 ix=rng.permutation(np.arange(start+2*stride_in,end-stride_in))
 chosen=[]
 path=work/(label+'.seq')
 with path.open('wb') as stream:
  for i in ix:
   # Inputs two native frames apart; predict one or two native frames ahead.
   h=1+(len(chosen)%stride_in)
   ids=[i-2*stride_in,i-stride_in,i,i+h]
   q=f[ids]
   gaps=np.abs(np.diff(q.astype(np.float32),axis=0)).mean(axis=(1,2))/255
   if gaps.max()>.23 or gaps.min()<.0004:continue
   if any(abs(i-j)<max(6,3*stride_in) for j in chosen):continue
   stream.write(struct.pack('<f',h/stride_in));stream.write(q.tobytes());chosen.append(int(i))
   if len(chosen)==count:break
 assert len(chosen)>=count,(name,label,len(chosen))
 dst=work/(label+'.features')
 subprocess.run([str(exe),str(path),str(dst)],check=True)
 data=dst.read_bytes();n=3072;stride=n*79
 assert len(data)==count*stride
 q=[];y=[]
 for off in range(0,len(data),stride):
  q.append(np.frombuffer(data,'<f4',n*19,off).reshape(n,19))
  y.append(np.frombuffer(data,'u1',n*3,off+n*76).reshape(n,3).astype(np.float32)/255)
 return pack(np.stack(q),np.stack(y))

def pack(q,y):
 c=q[...,7:].reshape(*q.shape[:-1],4,3)
 x=np.clip((c.max(-2)-c.min(-2)).sum(-1)*4,0,3)
 b=np.clip((c[...,0,:].mean(-1)-.15)/.70,0,1)
 a=np.maximum(0,1-np.abs(x[...,None]-np.arange(4,dtype=np.float32)))
 return q[...,:7],c,np.concatenate([a*(1-b[...,None]),a*b[...,None]],-1),y
def forward(d,w):
 q,c,b,y=d;z=q+b@w;g=np.exp(z[...,:4]-z[...,:4].max(-1,keepdims=True));g/=g.sum(-1,keepdims=True)
 mix=(g[...,None]*c).sum(-2);r=np.tanh(z[...,4:]);p=mix+.1*r
 return np.clip(p,0,1),p,g,mix,r
def loss(d,w):return float(np.abs(forward(d,w)[0]-d[-1]).mean())
def grad(d,w):
 _,c,b,y=d;p,raw,g,mix,r=forward(d,w)
 e=np.clip((p-y)/.015,-1,1)*((raw>0)&(raw<1))
 dz=np.concatenate([g*((c-mix[...,None,:])*e[...,None,:]).sum(-1),.1*(1-r*r)*e],-1)
 return b.reshape(-1,8).T@dz.reshape(-1,7)/np.prod(b.shape[:-1])
raw=(work/'FG'/'Round1005-validation.bin').read_bytes()
bank=np.frombuffer(raw[4:],'<f4').reshape(8,2,192,22)
bank=pack(bank[...,:19],bank[...,19:])
def bankmetrics(w):
 p=forward(bank,w)[0];y=bank[-1];e=np.abs(p-y).mean((-1,-2));t=np.abs((p[:,1]-p[:,0])-(y[:,1]-y[:,0])).mean((-1,-2))
 return np.concatenate([e,t[:,None]],1).flatten()
base=bankmetrics(zero)
def protected(w):
 r=bankmetrics(w)/base-1
 return r.max()<=.005 and r.mean()<=0
assert protected(w0)
games=list(videos)
# Keep each recording's train/validation/test windows disjoint.
tr={};va={};te={};counts={}
for g in games:
 try:
  n=min(96,max(32,int(len(videos[g])*.025)))
  v=min(32,max(12,int(len(videos[g])*.007)))
  tr[g]=sequences(g,.02,.54,n,g+'-train')
  va[g]=sequences(g,.60,.77,v,g+'-validation')
  te[g]=sequences(g,.83,.99,v,g+'-test')
  counts[g]={'training':n,'validation':v,'test':v,'input_interval_frames':max(2,round(meta[g]['fps']/60))}
 except Exception as e:
  print('Skipping insufficient motion samples',g,str(e),flush=True)
  tr.pop(g,None);va.pop(g,None);te.pop(g,None)
games=list(te)
assert len(games)>=2 and any(g!='Freedoom' for g in games)
ref={g:min(loss(va[g],zero),loss(va[g],previous)) for g in games}
train_ref={g:loss(tr[g],zero) for g in games}
def objective(w):
 values=[loss(va[g],w)/ref[g]-1 for g in games]
 return max(values)+.5*np.mean(values),values
best=w0.copy();score=objective(best)[0];chosen=None
for lr in [.0001,.0003,.001,.003]:
 w=w0.copy();m=np.zeros_like(w);v=np.zeros_like(w)
 for step in range(1,301):
  pix=rng.choice(3072,512,replace=False);gs=[]
  for name in games:
   ids=rng.choice(counts[name]['training'],10,replace=False)
   d=tuple(t[ids][:,pix] for t in tr[name])
   gs.append(grad(d,w)/max(train_ref[name],1e-6))
  g=np.mean(gs,axis=0)+.1*grad(bank,w)/max(loss(bank,zero),1e-6)
  m=.9*m+.1*g;v=.999*v+.001*g*g
  w=np.clip(w-lr*(m/(1-.9**step))/(np.sqrt(v/(1-.999**step))+1e-8),-.12,.12)
  if step%10==0:
   for factor in [1,.5,.25,.125,.0625,.03125]:
    c=w0+(w-w0)*factor
    if not protected(c):continue
    value,by_game=objective(c)
    if value<score-1e-10:
     score=value;best=c.copy();chosen={'lr':lr,'step':step,'scale':factor,'validation_relative_changes':dict(zip(games,by_game))}
     print('Balanced validation improvement',chosen,score,flush=True)
datasets={g+' '+label:d[g] for label,d in [('train',tr),('validation',va),('held-out',te)] for g in games}
metrics={k:{'round1005':loss(d,zero),'round1006':loss(d,previous),'candidate':loss(d,best)} for k,d in datasets.items()}
rr=bankmetrics(best)/base-1
approved=bool(chosen and protected(best) and all(metrics[k]['candidate']<min(metrics[k]['round1005'],metrics[k]['round1006']) for k in [g+' '+split for g in games for split in ['validation','held-out']]))
report={'real_gameplay':True,'sources':meta,'used_recordings':games,'sample_counts':counts,'optimizer_steps':1200,'starting_model':'Round1005 zero adapter','metric':'64x48 RGB MAE; recorded future frames only; input rate source FPS / input_interval_frames','metrics':metrics,'max_protected_regression_percent':float(rr.max()*100),'mean_protected_change_percent':float(rr.mean()*100),'candidate_selection':chosen,'approved':approved,'note':'60 FPS sources simulate 30 FPS input; 120 FPS sources simulate 60 FPS input. Encoded FPS and near-duplicate checks do not prove original render FPS. Freedoom is reused; new videos split temporally. No native-resolution or 320Hz latency verification.'}
(out/'report.json').write_text(json.dumps(report,indent=2))
print(json.dumps(report,indent=2),flush=True)
if approved:(out/'Round1009-gameplay-candidate.bin').write_bytes(struct.pack('<I',0x10050001)+best.astype('<f4').tobytes())
else:print('No candidate exported: held-out improvement or safety criteria not satisfied.')
