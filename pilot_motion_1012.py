import pathlib, subprocess, json, zipfile, hashlib, re, time, os, shutil
from fractions import Fraction
import numpy as np
import cv2
import torch
from torch import nn
from torch.nn import functional as F
torch.set_num_threads(3)
cv2.setNumThreads(1)
torch.manual_seed(1010)
rng=np.random.default_rng(1010)
W,H=160,96
root=pathlib.Path.cwd()
work=root/'motion-data';work.mkdir(exist_ok=True)
out=root/'motion-results';out.mkdir(exist_ok=True)
# Compare the actual native-sized output. Old neural internals remain 64x48.
import base64, io, struct
archive=base64.b64decode((root/'FG-V1-Round1005-CI.txt').read_text())
assert hashlib.sha256(archive).hexdigest()=='df276ae904c3553310278a1d6914f0477004a6f4331849bec12adc0573700358'
zipfile.ZipFile(io.BytesIO(archive)).extractall(work)
src=work/'FG'/'Source'
compare=r'''
#define main original_parity_main
#include "neural_test.cpp"
#undef main
int main(int argc,char** argv){
 if(argc!=4)return 2;
 ifstream in(argv[1],ios::binary), weights(argv[3],ios::binary);ofstream out(argv[2],ios::binary);
 constexpr int w=160,h=96,n=w*h;Neural model;model.init(0,0,w,h,w,w);
 float adapters[2][56]{};if(!weights.read((char*)adapters[1],sizeof(adapters[1])))return 5;
 vector<unsigned char> rgb(n*3);vector<uchar4> color(n),dst(n);float horizon;int samples=0;
 while(in.read((char*)&horizon,4)){
  for(int k=0;k<3;k++){if(!in.read((char*)rgb.data(),rgb.size()))return 3;
   for(int i=0;i<n;i++)color[i]=make_uchar4(rgb[3*i+2],rgb[3*i+1],rgb[3*i],255);
   model.prepare((uintptr_t)color.data(),k>0);}
  for(auto& adapter:adapters){check(cuMemcpyHtoD(model.adapter,adapter,sizeof(adapter)));model.generate((uintptr_t)color.data(),(uintptr_t)dst.data(),horizon);
   for(int i=0;i<n;i++){rgb[3*i]=dst[i].z;rgb[3*i+1]=dst[i].y;rgb[3*i+2]=dst[i].x;}out.write((char*)rgb.data(),rgb.size());}
  if(!in.read((char*)rgb.data(),rgb.size()))return 4;
  out.write((char*)rgb.data(),rgb.size());++samples;
 }cout<<"Native comparisons "<<samples<<"\n";return !out;
}
'''
(src/'native_compare.cpp').write_text(compare)
exe=src/'native_compare'
subprocess.run(['g++','-O2','-std=c++20',str(src/'native_compare.cpp'),'-o',str(exe)],check=True)
weights=work/'weights.bin'
starting=base64.b64decode('AQAFEI/CdT2PwnW9AItzvY/Cdb00VtA5lGGHOoRMjTqPwnU92RozvY/Cdb2PwnW97MJXu/xDn7vPgPS7j8J1PbNEQD0xD3S9VkByvcaq2LwMDg+9W4TbvI/CdT2Aal89FfBxvQMMcL1EA428BLcOvez0x7s6xXQ9eXpnvTc3bb2PwnW9zQdxun/KOLuefSu7j8J1PdDduLwyFXS9j8J1vR4WkjsWfPM7wN8MPMM9dT1nU1A9QpJyvQwtcr12wCg9iSklPRYNMD3Tr3U9m4lgPWc8cr2L1m+9yztFPVt4Tj0CL1U9')
assert len(starting)==228
weights.write_bytes(starting[4:])
# Verify exact output byte count before retrieving footage.
smoke=work/'baseline-smoke.seq';dest=work/'baseline-smoke.out'
with smoke.open('wb') as fh:
 fh.write(struct.pack('<f',.5));fh.write(bytes([90])*(4*W*H*3))
subprocess.run([str(exe),str(smoke),str(dest),str(weights)],check=True)
assert dest.stat().st_size==3*W*H*3
print('Native comparator preflight passed',flush=True)
# Cache only the two verified video members, not 1.92 GB of redundant files.
cache=root/'video-cache';cache.mkdir(exist_ok=True)
names=['SSIM/Videos/Playing/Playing120.mp4','SSIM/Videos/Standing/Standing120.mp4']
url='https://zenodo.org/records/15827442/files/SSIM.zip?download=1'
paths=[cache/pathlib.PurePosixPath(n).name for n in names]
if not all(p.is_file() and p.stat().st_size==size for p,size in zip(paths,[114278860,38854333])):
 try:
  from remotezip import RemoteZip
  with RemoteZip(url,timeout=30) as z:
   for n,p in zip(names,paths):
    with z.open(n) as f,p.open('wb') as o:shutil.copyfileobj(f,o,1024*1024)
 except Exception as e:
  print('Range extraction unavailable; full ZIP fallback',repr(e),flush=True)
  p=work/'SSIM.zip'
  subprocess.run(['curl','-fL','--retry','1','--connect-timeout','20','--max-time','1200','-o',str(p),url],check=True)
  with zipfile.ZipFile(p) as z:
   for n,d in zip(names,paths):
    with z.open(n) as f,d.open('wb') as o:shutil.copyfileobj(f,o,1024*1024)
  p.unlink()
assert all(p.stat().st_size==size for p,size in zip(paths,[114278860,38854333]))
videos=[]; metadata=[]
def probe(p):
 info=json.loads(subprocess.check_output(['ffprobe','-v','error','-select_streams','v:0','-show_entries','stream=avg_frame_rate,r_frame_rate,width,height,codec_name','-of','json',str(p)]))['streams'][0]
 return info
for member,dest in zip(names,paths):
 info=probe(dest);fps=float(Fraction(info['avg_frame_rate']))
 assert fps==120.0
 frames=np.frombuffer(subprocess.check_output(['ffmpeg','-v','error','-i',str(dest),'-map','0:v:0','-frames:v','3600','-vf',f'scale={W}:{H}:flags=area','-fps_mode','passthrough','-pix_fmt','rgb24','-f','rawvideo','-']),np.uint8).reshape(-1,H,W,3)
 assert len(frames)>=240
 near=float(np.mean(np.abs(np.diff(frames.astype(np.int16),axis=0)).mean(axis=(1,2,3))>.05))
 assert near>.75
 videos.append(frames);metadata.append({'member':member,'fps':fps,'frames':len(frames),'near_distinct_fraction':near,'original_resolution':[info['width'],info['height']]})
 print('Accepted',metadata[-1],flush=True)
assert len(videos)>=2,'Two distinct >=120 FPS recordings required; no lower-FPS fallback'
# First recording for training/validation/temporal test. Remaining recording(s)
# completely excluded from optimization or candidate selection.
dis=cv2.DISOpticalFlow_create(cv2.DISOPTICAL_FLOW_PRESET_FAST)
grid=np.stack(np.meshgrid(np.arange(W,dtype=np.float32),np.arange(H,dtype=np.float32)),axis=-1)
def flow(a,b):
 return dis.calc(cv2.cvtColor(a,cv2.COLOR_RGB2GRAY),cv2.cvtColor(b,cv2.COLOR_RGB2GRAY),None)
def prep(rec,lo,hi,count,label):
 frames=videos[rec]; stride=round(metadata[rec]['fps']/60)
 ids=rng.permutation(np.arange(int(len(frames)*lo)+2*stride,int(len(frames)*hi)-stride))
 x=[]; fl=[]; y=[]; selections=[]; rgbseq=work/(label+'.seq')
 import struct
 with rgbseq.open('wb') as stream:
  for i in ids:
   if any(abs(i-j)<max(3,2*stride) for j in selections):continue
   h=1+(len(x)%stride); a,b,c,t=frames[[i-2*stride,i-stride,i,i+h]]
   gaps=np.abs(np.diff(np.stack([a,b,c,t]).astype(np.int16),axis=0)).mean(axis=(1,2,3))/255
   if gaps.max()>.20 or gaps.min()<.0002:continue
   bc=flow(c,b); ab=flow(b,a)
   aligned=cv2.remap(ab,grid+bc,None,cv2.INTER_LINEAR,borderMode=cv2.BORDER_REPLICATE)
   hratio=h/stride
   features=np.concatenate([c/255.,b/255.,a/255.,np.clip(bc/8,-2,2),np.clip(aligned/8,-2,2),np.full((H,W,1),hratio)],axis=-1)
   x.append(features.transpose(2,0,1).astype(np.float32));fl.append(bc.transpose(2,0,1));y.append(t.transpose(2,0,1).astype(np.float32)/255)
   stream.write(struct.pack('<f',hratio));stream.write(np.stack([a,b,c,t]).tobytes());selections.append(int(i))
   if len(x)>=count:break
 assert len(x)>=12,(label,len(x))
 print(label,'samples',len(x),'source',rec,flush=True)
 return tuple(torch.from_numpy(np.stack(v)) for v in [x,fl,y]),rgbseq
train,_=prep(0,0,.56,32,'train')
val,valfile=prep(0,.62,.78,12,'validation')
tests=[prep(0,.84,1,12,'same-recording-test')]
for i in range(1,len(videos)):tests.append(prep(i,.02,.98,12,'external-test-'+str(i)))
class MotionNet(nn.Module):
 def __init__(self):
  super().__init__()
  self.net=nn.Sequential(nn.Conv2d(13,24,3,padding=1),nn.LeakyReLU(.1),nn.Conv2d(24,24,3,padding=1),nn.LeakyReLU(.1),nn.Conv2d(24,8,3,padding=1))
  nn.init.zeros_(self.net[-1].weight);nn.init.zeros_(self.net[-1].bias)
  with torch.no_grad():self.net[-1].bias[4]=-5
 def estimate(self,x):return self.net(x[:,:13])
 def place(self,x,f,estimate,h):
  velocity=2*torch.tanh(estimate[:,:2]);acceleration=2*torch.tanh(estimate[:,2:4])
  analytic=(f-x[:,11:13]*8).clamp(-4,4)
  d=(f+velocity)*h+.5*analytic*(h+h*h)+acceleration*h*h
  latest=warp(x[:,:3],d);prev=warp(x[:,3:6],d+warp(f,d))
  alpha=torch.sigmoid(estimate[:,4:5])*h.clamp(0,1)
  residual=.04*torch.tanh(estimate[:,5:8])*h.clamp(0,1)
  pred=(latest*(1-alpha)+prev*alpha+residual).clamp(0,1)
  activity=(x[:,:3]-x[:,3:6]).abs().amax(1,keepdim=True)+(x[:,3:6]-x[:,6:9]).abs().amax(1,keepdim=True)+x[:,9:13].abs().amax(1,keepdim=True)+f.abs().amax(1,keepdim=True)
  static=F.max_pool2d(activity,3,1,1)==0
  pred=torch.where(static | (h==0),x[:,:3],pred)
  return pred,torch.cat([velocity,acceleration],1)
 def forward(self,x,f):return self.place(x,f,self.estimate(x),x[:,13:14])
def warp(im,d):
 n,c,h,w=im.shape
 yy,xx=torch.meshgrid(torch.linspace(-1,1,h,device=im.device,dtype=im.dtype),torch.linspace(-1,1,w,device=im.device,dtype=im.dtype),indexing='ij')
 g=torch.stack((xx,yy),-1).unsqueeze(0)+d.permute(0,2,3,1)*im.new_tensor([2/(w-1),2/(h-1)])
 return F.grid_sample(im,g,mode='bilinear',padding_mode='border',align_corners=True)
net=MotionNet()
def evaluate(d,model):
 x,f,y=d
 err=[]; static=[]; const=[]; edge=[]; psnr=[]; ssim=[]; analytic=[]
 with torch.no_grad():
  for j in range(0,len(x),4):
   xx,ff,yy=x[j:j+4],f[j:j+4],y[j:j+4]
   pr,_=model(xx,ff)
   err.append((pr-yy).abs().mean((1,2,3)))
   psnr.append(-10*torch.log10((pr-yy).square().mean((1,2,3)).clamp_min(1e-12)))
   g=torch.exp(-torch.arange(-5,6,dtype=pr.dtype).square()/(2*1.5**2));g=g/g.sum()
   k=(g[:,None]*g[None,:]).reshape(1,1,11,11).repeat(3,1,1,1)
   blur=lambda v:F.conv2d(v,k,groups=3)
   mx,my=blur(pr),blur(yy)
   vx,vy=blur(pr*pr)-mx*mx,blur(yy*yy)-my*my
   cov=blur(pr*yy)-mx*my
   ssim.append((((2*mx*my+.0001)*(2*cov+.0009))/((mx*mx+my*my+.0001)*(vx+vy+.0009))).mean((1,2,3)))
   const.append((warp(xx[:,:3],ff*xx[:,13:14])-yy).abs().mean((1,2,3)))
   static.append((xx[:,:3]-yy).abs().mean((1,2,3)))
   h=xx[:,13:14]; aa=(ff-xx[:,11:13]*8).clamp(-4,4)
   analytic.append((warp(xx[:,:3],ff*h+.5*aa*(h+h*h))-yy).abs().mean((1,2,3)))
   edge.append(((pr[:,:,:,1:]-pr[:,:,:,:-1])-(yy[:,:,:,1:]-yy[:,:,:,:-1])).abs().mean((1,2,3)))
 return {k:float(torch.cat(v).mean()) for k,v in [('learned_motion',err),('constant_velocity_DIS',const),('last_frame',static),('learned_edge_error',edge),('PSNR_dB',psnr),('SSIM_RGB',ssim),('analytic_acceleration',analytic)]}
def old_mae(seq):
 dest=seq.with_suffix('.native')
 subprocess.run([str(exe),str(seq),str(dest),str(weights)],check=True)
 arr=np.fromfile(dest,np.uint8).reshape(-1,3,H,W,3).astype(np.float32)/255
 result={'round1005':float(np.abs(arr[:,0]-arr[:,2]).mean()),'round1006':float(np.abs(arr[:,1]-arr[:,2]).mean())}
 dest.unlink()
 return result
baseline_val=old_mae(valfile)
initial=evaluate(val,net)
print('Validation baseline',baseline_val,initial,flush=True)
best=initial['learned_motion'];state={k:v.detach().clone() for k,v in net.state_dict().items()};beststep=0
opt=torch.optim.AdamW(net.parameters(),lr=.0007,weight_decay=.0001)
for step in range(1,21):
 ids=rng.choice(len(train[0]),4,replace=False)
 x,f,y=(v[ids] for v in train)
 # random crop for speed, full-frame evaluation for selection
 iy=int(rng.integers(0,H-48+1));ix=int(rng.integers(0,W-64+1))
 x,f,y=(v[:,:,iy:iy+48,ix:ix+64] for v in (x,f,y))
 pr,delta=net(x,f)
 # Ignore crop boundary where optical-flow sampling may be clipped.
 a=pr[:,:,8:-8,8:-8];b=y[:,:,8:-8,8:-8]
 loss=(a-b).abs().mean()+.20*(a-b).square().mean()+.18*((a[:,:,:,1:]-a[:,:,:,:-1])-(b[:,:,:,1:]-b[:,:,:,:-1])).abs().mean()+.10*((a[:,:,1:,:]-a[:,:,:-1,:])-(b[:,:,1:,:]-b[:,:,:-1,:])).abs().mean()+.0003*delta.abs().mean()
 opt.zero_grad();loss.backward();torch.nn.utils.clip_grad_norm_(net.parameters(),1);opt.step()
 if step%5==0:
  score=evaluate(val,net)
  print('Step',step,'loss',float(loss.detach()),'validation',score,flush=True)
  if score['learned_motion']<best:
   best=score['learned_motion'];beststep=step;state={k:v.detach().clone() for k,v in net.state_dict().items()}
 if step==15:
  for group in opt.param_groups:group['lr']=.0002
net.load_state_dict(state)
results={'validation':{**baseline_val,**evaluate(val,net)}}
for i,(d,seq) in enumerate(tests):results['test_'+str(i)]={**old_mae(seq),**evaluate(d,net)}
approved=bool(beststep and all(m['learned_motion']<min(m['round1005'],m['round1006'],m['constant_velocity_DIS'],m['analytic_acceleration'],m['last_frame']) for m in results.values()))
report={'source':'https://doi.org/10.5281/zenodo.15827442','recordings':metadata,'training_sequences':len(train[0]),'validation_sequences':len(val[0]),'test_sequences':[len(d[0]) for d,_ in tests],'parameters':sum(p.numel() for p in net.parameters()),'steps':20,'best_step':beststep,'resolution':[W,H],'simulated_input_fps':60,'results':results,'pilot_beats_baselines':approved,'notes':'Short 20-step real-footage pilot; analytical acceleration plus learned corrections, no deployment. PSNR/SSIM at 160x96 on own footage are not directly comparable to published Surge 1080p tests. Compare old host reference on identical targets. No CUDA implementation, original 24 protected feature-bank tests not applicable to new architecture, no live latency or native-resolution verification. New model never replaces old pipeline automatically. 120 FPS allows 8.33 ms supervision, not 3.125 ms.'}
(out/'report.json').write_text(json.dumps(report,indent=2))
print(json.dumps(report,indent=2),flush=True)
# Save research checkpoint even when rejected, clearly labeled; never install.
torch.save({'state_dict':net.state_dict(),'report':report},out/('Round1012-pilot-only.pt' if approved else 'Round1012-pilot-only.pt'))
