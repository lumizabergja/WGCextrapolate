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
# Use precisely the existing host neural evaluator, with higher-resolution
# input dimensions. Do not execute its older dataset or optimizer.
old=(root/'train_real_gameplay.py').read_text()
prefix=old[:old.index('sources=[')]
prefix=prefix.replace('constexpr int w=64,h=48,n=w*h','constexpr int w=160,h=96,n=w*h')
exec(prefix,globals())
# prefix defines work/out for old script; restore experiment destinations
work=root/'motion-data';out=root/'motion-results'
rng=np.random.default_rng(1010)
def get(url,p):
 subprocess.run(['curl','-fL','--retry','2','--connect-timeout','20','--max-time','900','--max-filesize','2500000000','-o',str(p),url],check=True)
p=work/'SSIM.zip'
get('https://zenodo.org/records/15827442/files/SSIM.zip?download=1',p)
videos=[]; metadata=[]
def probe(p):
 info=json.loads(subprocess.check_output(['ffprobe','-v','error','-select_streams','v:0','-show_entries','stream=avg_frame_rate,r_frame_rate,width,height,codec_name','-of','json',str(p)]))['streams'][0]
 return info
with zipfile.ZipFile(p) as z:
 members=[f for f in z.infolist() if not f.is_dir()]
 print('Archive members:',[(f.filename,f.file_size) for f in members],flush=True)
 candidates=[f for f in members if pathlib.PurePosixPath(f.filename).suffix.lower() in ('.mp4','.mkv','.webm','.h264','.264','.avc','.mov','.hevc','.h265','.bin','.raw','.avi')]
 # Prefer original 120 fps MP4 then raw streams; no inferred high FPS for
 # downsampled files or raw streams lacking source identification.
 def rank(f):
  name=f.filename.lower()
  return (0 if re.search(r'(?<!\d)120(?!\d)',name) else 1 if pathlib.PurePosixPath(name).suffix in ('.264','.h264','.avc','.bin','.raw') else 2,-f.file_size)
 for i,f in enumerate(sorted(candidates,key=rank)):
  if len(videos)>=4:break
  if re.search(r'(?<!\d)(24|30|40|45|50|60|72|80|90)(?:\s*fps|[_\-. /]|$)',f.filename.lower()):continue
  suffix=pathlib.PurePosixPath(f.filename).suffix.lower()
  dest=work/('source'+str(i)+suffix)
  if f.file_size>2300000000:continue
  try:
   with z.open(f) as fi,dest.open('wb') as fo:shutil.copyfileobj(fi,fo,1024*1024)
   raw=suffix in ('.h264','.264','.avc','.hevc','.h265')
   info=probe(dest)
   def rate(key):
    try:return float(Fraction(info.get(key,'0/1')))
    except:return 0
   measured=rate('avg_frame_rate') or rate('r_frame_rate')
   # Dataset authors identify original raw H.264 captures as 120 fps.
   # A raw stream with explicit contrary rate is not silently upsampled.
   raw_documented=raw and ('120' in f.filename or not re.search(r'downsampl|reduc',f.filename.lower()))
   fps=120.0 if raw_documented and (measured==0 or 119<=measured<=121) else measured
   if not 119<=fps<=241:raise ValueError('Not verified high rate: '+str(measured))
   cmd=['ffmpeg','-v','error']
   if raw and measured==0:cmd+=['-r',str(fps)]
   cmd+=['-i',str(dest),'-map','0:v:0','-frames:v','3600','-vf',f'scale={W}:{H}:flags=area','-fps_mode','passthrough','-pix_fmt','rgb24','-f','rawvideo','-']
   frames=np.frombuffer(subprocess.check_output(cmd),np.uint8).reshape(-1,H,W,3)
   if len(frames)<240:raise ValueError('Too few frames')
   near=float(np.mean(np.abs(np.diff(frames.astype(np.int16),axis=0)).mean(axis=(1,2,3))>.05))
   if near<.75:raise ValueError('Duplicate/near-static fraction too high')
   # Avoid using two container versions of the same recording.
   duplicate=False
   for v in videos:
    n=min(len(v),len(frames),120)
    if np.abs(v[:n:4].astype(np.int16)-frames[:n:4].astype(np.int16)).mean()<2:duplicate=True
   if duplicate:raise ValueError('Duplicate recording')
   videos.append(frames); metadata.append({'member':f.filename,'fps':fps,'ffprobe_fps':measured,'fps_basis':'container/stream metadata' if measured else 'documented raw source rate','frames':len(frames),'near_distinct_fraction':near,'original_resolution':[info['width'],info['height']]})
   print('Accepted',metadata[-1],flush=True)
  except Exception as e:print('Skipped',f.filename,repr(e),flush=True)
  finally:dest.unlink(missing_ok=True)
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
train,_=prep(0,0,.56,144,'train')
val,valfile=prep(0,.62,.78,32,'validation')
tests=[prep(0,.84,1,32,'same-recording-test')]
for i in range(1,len(videos)):tests.append(prep(i,.02,.98,48,'external-test-'+str(i)))
class MotionNet(nn.Module):
 def __init__(self):
  super().__init__()
  # No time/horizon channel: cache one estimate per input triplet.
  self.net=nn.Sequential(nn.Conv2d(13,24,3,padding=1),nn.LeakyReLU(.1),nn.Conv2d(24,24,3,padding=1),nn.LeakyReLU(.1),nn.Conv2d(24,8,3,padding=1))
  nn.init.zeros_(self.net[-1].weight);nn.init.zeros_(self.net[-1].bias)
  with torch.no_grad():self.net[-1].bias[4]=-5
 def estimate(self,x):
  return self.net(x[:,:13])
 def place(self,x,f,estimate,h):
  velocity=2*torch.tanh(estimate[:,:2])
  acceleration=2*torch.tanh(estimate[:,2:4])
  displacement=(f+velocity)*h+acceleration*h*h
  latest=warp(x[:,:3],displacement)
  prev=warp(x[:,3:6],displacement+warp(f,displacement))
  # Secondary source for exposed pixels, small bounded texture correction.
  alpha=torch.sigmoid(estimate[:,4:5])*torch.clamp(h,0,1)
  residual=.04*torch.tanh(estimate[:,5:8])*torch.clamp(h,0,1)
  return torch.clamp(latest*(1-alpha)+prev*alpha+residual,0,1),torch.cat([velocity,acceleration],1)
 def forward(self,x,f):
  return self.place(x,f,self.estimate(x),x[:,13:14])
def warp(im,d):
 n,c,h,w=im.shape
 yy,xx=torch.meshgrid(torch.linspace(-1,1,h),torch.linspace(-1,1,w),indexing='ij')
 g=torch.stack((xx,yy),-1).unsqueeze(0)+d.permute(0,2,3,1)*torch.tensor([2/(w-1),2/(h-1)])
 return F.grid_sample(im,g,mode='bilinear',padding_mode='border',align_corners=True)
net=MotionNet()
def evaluate(d,model):
 x,f,y=d
 err=[]; static=[]; const=[]; edge=[]; psnr=[]; ssim=[]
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
   edge.append(((pr[:,:,:,1:]-pr[:,:,:,:-1])-(yy[:,:,:,1:]-yy[:,:,:,:-1])).abs().mean((1,2,3)))
 return {k:float(torch.cat(v).mean()) for k,v in [('learned_motion',err),('constant_velocity_DIS',const),('last_frame',static),('learned_edge_error',edge),('PSNR_dB',psnr),('SSIM_RGB',ssim)]}
def old_mae(seq):
 dest=seq.with_suffix('.features')
 subprocess.run([str(exe),str(seq),str(dest)],check=True)
 b=dest.read_bytes();n=W*H;stride=n*79
 assert len(b)%stride==0
 results=[[],[]]
 for off in range(0,len(b),stride):
  q=np.frombuffer(b,'<f4',n*19,off).reshape(n,19);y=np.frombuffer(b,'u1',n*3,off+n*76).reshape(n,3).astype(np.float32)/255
  c=q[:,7:].reshape(n,4,3)
  v=np.clip((c.max(1)-c.min(1)).sum(-1)*4,0,3);l=np.clip((c[:,0,:].mean(-1)-.15)/.70,0,1)
  a=np.maximum(0,1-np.abs(v[:,None]-np.arange(4,dtype=np.float32)))
  features=np.concatenate([a*(1-l[:,None]),a*l[:,None]],1)
  for j,w in enumerate([zero,previous]):
   z=q[:,:7]+features@w;g=np.exp(z[:,:4]-z[:,:4].max(-1,keepdims=True));g/=g.sum(-1,keepdims=True)
   pred=np.clip((g[:,:,None]*c).sum(1)+.1*np.tanh(z[:,4:]),0,1)
   results[j].append(float(np.abs(pred-y).mean()))
 dest.unlink()
 return {'round1005':float(np.mean(results[0])),'round1006':float(np.mean(results[1]))}
baseline_val=old_mae(valfile)
initial=evaluate(val,net)
print('Validation baseline',baseline_val,initial,flush=True)
best=initial['learned_motion'];state={k:v.detach().clone() for k,v in net.state_dict().items()};beststep=0
opt=torch.optim.AdamW(net.parameters(),lr=.0007,weight_decay=.0001)
for step in range(1,1201):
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
 if step%100==0:
  score=evaluate(val,net)
  print('Step',step,'loss',float(loss.detach()),'validation',score,flush=True)
  if score['learned_motion']<best:
   best=score['learned_motion'];beststep=step;state={k:v.detach().clone() for k,v in net.state_dict().items()}
 if step==800:
  for group in opt.param_groups:group['lr']=.0002
net.load_state_dict(state)
results={'validation':{**baseline_val,**evaluate(val,net)}}
for i,(d,seq) in enumerate(tests):results['test_'+str(i)]={**old_mae(seq),**evaluate(d,net)}
approved=bool(beststep and all(m['learned_motion']<min(m['round1005'],m['round1006'],m['constant_velocity_DIS'],m['last_frame']) for m in results.values()))
report={'source':'https://doi.org/10.5281/zenodo.15827442','recordings':metadata,'training_sequences':len(train[0]),'validation_sequences':len(val[0]),'test_sequences':[len(d[0]) for d,_ in tests],'parameters':sum(p.numel() for p in net.parameters()),'steps':1200,'best_step':beststep,'resolution':[W,H],'simulated_input_fps':60,'results':results,'approved_for_further_gpu_testing':approved,'notes':'Offline cacheable velocity/acceleration predictor with two-source visibility blending and bounded RGB residual. PSNR/SSIM at 160x96 on own footage are not directly comparable to published Surge 1080p tests. Compare old host reference on identical targets. No CUDA implementation, original 24 protected feature-bank tests not applicable to new architecture, no live latency or native-resolution verification. New model never replaces old pipeline automatically. 120 FPS allows 8.33 ms supervision, not 3.125 ms.'}
(out/'report.json').write_text(json.dumps(report,indent=2))
print(json.dumps(report,indent=2),flush=True)
# Save research checkpoint even when rejected, clearly labeled; never install.
torch.save({'state_dict':net.state_dict(),'report':report},out/('Round1011-motion-candidate.pt' if approved else 'Round1011-research-only-rejected.pt'))
