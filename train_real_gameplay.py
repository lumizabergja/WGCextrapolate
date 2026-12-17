import base64, hashlib, io, json, pathlib, struct, subprocess, zipfile
import numpy as np
root=pathlib.Path.cwd()
work=root/'gameplay-training';work.mkdir(exist_ok=True)
out=root/'gameplay-results';out.mkdir(exist_ok=True)
seed=1006
rng=np.random.default_rng(seed)
archive=base64.b64decode((root/'FG-V1-Round1005-CI.txt').read_text())
assert hashlib.sha256(archive).hexdigest()=='df276ae904c3553310278a1d6914f0477004a6f4331849bec12adc0573700358'
zipfile.ZipFile(io.BytesIO(archive)).extractall(work)
src=work/'FG'/'Source'
starting=base64.b64decode('AQAFEI/CdT2PwnW9AItzvY/Cdb00VtA5lGGHOoRMjTqPwnU92RozvY/Cdb2PwnW97MJXu/xDn7vPgPS7j8J1PbNEQD0xD3S9VkByvcaq2LwMDg+9W4TbvI/CdT2Aal89FfBxvQMMcL1EA428BLcOvez0x7s6xXQ9eXpnvTc3bb2PwnW9zQdxun/KOLuefSu7j8J1PdDduLwyFXS9j8J1vR4WkjsWfPM7wN8MPMM9dT1nU1A9QpJyvQwtcr12wCg9iSklPRYNMD3Tr3U9m4lgPWc8cr2L1m+9yztFPVt4Tj0CL1U9')
assert len(starting)==228 and struct.unpack('<I',starting[:4])[0]==0x10050001
w0=np.frombuffer(starting[4:],'<f4').copy().reshape(8,7)
zero=np.zeros_like(w0)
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
 ('Xonotic','https://upload.wikimedia.org/wikipedia/commons/b/b9/Xonotic_0-8-2_gameplay.webm','Drummyfish; Xonotic developers','GPL-3.0-or-later','https://commons.wikimedia.org/wiki/File:Xonotic_0-8-2_gameplay.webm'),
 ('Freedoom','https://upload.wikimedia.org/wikipedia/commons/3/3e/Freedoom_-_Short_gameplay.webm','CapoFantasma97; Freedoom developers','CC BY-SA 4.0','https://commons.wikimedia.org/wiki/File:Freedoom_-_Short_gameplay.webm')]
videos={};meta={}
for name,url,author,license,page in sources:
 p=work/(name+'.webm')
 subprocess.run(['curl','--fail','--location','--retry','2','--connect-timeout','15','--max-time','180','--user-agent','FGGameplayResearch/1.0 (research video analysis)','-o',str(p),url],check=True)
 info=json.loads(subprocess.check_output(['ffprobe','-v','error','-select_streams','v:0','-show_entries','stream=avg_frame_rate,width,height','-of','json',str(p)]))['streams'][0]
 from fractions import Fraction
 fps=float(Fraction(info['avg_frame_rate']))
 assert fps>=24, (name,fps)
 frames=subprocess.check_output(['ffmpeg','-v','error','-i',str(p),'-map','0:v:0','-vf','scale=64:48:flags=area','-fps_mode','passthrough','-pix_fmt','rgb24','-f','rawvideo','-'])
 frames=np.frombuffer(frames,np.uint8).reshape(-1,3072,3)
 videos[name]=frames
 meta[name]={'fps':fps,'decoded_frames':len(frames),'width':info['width'],'height':info['height'],'sha256':hashlib.sha256(p.read_bytes()).hexdigest(),'author':author,'license':license,'source':page}
 print(name,meta[name],flush=True)

def sequences(name,lo,hi,count,label):
 f=videos[name];start=int(len(f)*lo);end=int(len(f)*hi)
 ix=rng.permutation(np.arange(start+4,end-3))
 chosen=[]
 path=work/(label+'.seq')
 with path.open('wb') as stream:
  for i in ix:
   # Inputs two native frames apart; predict one or two native frames ahead.
   h=1+(len(chosen)%2)
   ids=[i-4,i-2,i,i+h]
   q=f[ids]
   gaps=np.abs(np.diff(q.astype(np.float32),axis=0)).mean(axis=(1,2))/255
   if gaps.max()>.23 or gaps.min()<.0004:continue
   if any(abs(i-j)<8 for j in chosen):continue
   stream.write(struct.pack('<f',h/2));stream.write(q.tobytes());chosen.append(int(i))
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
train=sequences('Xonotic',0,.55,96,'train')
val=sequences('Xonotic',.60,.78,36,'validation')
test1=sequences('Xonotic',.83,1,32,'xonotic-test')
test2=sequences('Freedoom',.02,.96,64,'freedoom-test')
before=loss(val,w0);best=w0.copy();score=before;chosen=None
for lr in [.0003,.001,.002]:
 w=w0.copy();m=np.zeros_like(w);v=np.zeros_like(w)
 for step in range(1,161):
  ids=rng.choice(96,12,replace=False);pix=rng.choice(3072,512,replace=False)
  d=tuple(t[ids][:,pix] for t in train);g=grad(d,w)
  m=.9*m+.1*g;v=.999*v+.001*g*g
  w=np.clip(w-lr*(m/(1-.9**step))/(np.sqrt(v/(1-.999**step))+1e-8),-.12,.12)
  if step%10==0:
   for factor in [1,.5,.25,.125,.0625,.03125]:
    c=w0+(w-w0)*factor
    if protected(c):
     value=loss(val,c)
     if value<score-1e-9:
      score=value;best=c.copy();chosen={'lr':lr,'step':step,'scale':factor}
      print('Validation improvement',chosen,score,flush=True)
datasets={'train':train,'validation':val,'Xonotic held-out':test1,'Freedoom independent game':test2}
metrics={k:{'round1005':loss(d,zero),'round1006':loss(d,w0),'candidate':loss(d,best)} for k,d in datasets.items()}
rr=bankmetrics(best)/base-1
approved=bool(chosen and protected(best) and all(metrics[k]['candidate']<metrics[k]['round1006'] for k in ['Xonotic held-out','Freedoom independent game']))
report={'real_gameplay':True,'sources':meta,'sample_counts':{'training':96,'validation':36,'xonotic_test':32,'freedoom_test':64},'optimizer_steps':480,'metric':'64x48 RGB mean absolute prediction error; input spacing two recorded frames; target 0.5 or 1 input intervals ahead','metrics':metrics,'max_protected_regression_percent':float(rr.max()*100),'mean_protected_change_percent':float(rr.mean()*100),'candidate_selection':chosen,'approved':approved,'note':'No native-resolution visual or 320Hz latency verification. Original strict live import may reject this bounded adapter.'}
(out/'report.json').write_text(json.dumps(report,indent=2))
print(json.dumps(report,indent=2),flush=True)
if approved:(out/'Round1007-gameplay-candidate.bin').write_bytes(struct.pack('<I',0x10050001)+best.astype('<f4').tobytes())
else:print('No candidate exported: held-out improvement or safety criteria not satisfied.')
