import argparse, json, pathlib, time
import cv2, numpy as np, torch
from fusion_1016 import Fusion,features,loss
from trajectory import prepare,predict
from benchmark_motion_1015 import read_samples,score,mean,probe

torch.set_num_threads(3);torch.manual_seed(1016)
rng=np.random.default_rng(1016)
root=pathlib.Path.cwd();out=root/'motion-results';out.mkdir(exist_ok=True)

def image(v):return torch.from_numpy(v.copy()).permute(2,0,1)
def data(sample):
 a,b,c,t=sample;x,m=features(a,b,c)
 return x,m,image(b),image(c),image(t)
def batch(rows):
 x,m,b,c,t=[torch.stack(z) for z in zip(*rows)]
 return x,m,b.float()/255,c.float()/255,t.float()/255

def valid(model,rows):
 model.eval();v=[]
 with torch.no_grad():
  for row in rows:
   x,m,b,c,t=batch([row]);p=model(x,m,b,c)
   v.append(float(loss(p,t,c)))
 return float(np.mean(v))

def train(trainrows,valrows,steps):
 model=Fusion();opt=torch.optim.AdamW(model.parameters(),lr=.0005,weight_decay=.0001)
 best=valid(model,valrows);state={k:v.clone() for k,v in model.state_dict().items()};beststep=0;initial=best
 for step in range(1,steps+1):
  model.train();idx=rng.choice(len(trainrows),min(2,len(trainrows)),replace=False)
  x,m,b,c,t=batch([trainrows[i] for i in idx]);p=model(x,m,b,c);l=loss(p,t,c)
  opt.zero_grad();l.backward();assert all(torch.isfinite(v.grad).all() for v in model.parameters());torch.nn.utils.clip_grad_norm_(model.parameters(),1.);opt.step()
  if step%25==0 or step==steps:
   v=valid(model,valrows);print('Step',step,'validation objective',v,flush=True)
   if v<best:best=v;beststep=step;state={k:v.clone() for k,v in model.state_dict().items()}
  if step==steps//2:
   for g in opt.param_groups:g['lr']=.00015
 model.load_state_dict(state);return model.eval(),{'initial':initial,'best':best,'best_step':beststep,'steps':steps}

def compare(model,samples):
 rows={}
 for a,b,c,t in samples:
  def add(name,p):rows.setdefault(name,[]).append(score(p,t,c))
  with torch.no_grad():
   x,m,bb,cc,tt=batch([data((a,b,c,t))]);p=model(x,m,bb,cc)
   pred=np.rint(p[0].permute(1,2,0).numpy()*255).clip(0,255).astype(np.uint8)
   add('fusion_1016',pred)
  e=prepare(a,b,c,1.,'medium');add('round1015',predict(c,e,.5,'inverse_full'));add('full_constant',predict(c,e,.5,'constant'))
  e=prepare(a,b,c,.25,'medium');add('quarter_constant',predict(c,e,.5,'constant'));add('last_frame',c)
 return {k:mean(v) for k,v in rows.items()}

def run(smoke=False):
 if smoke:
  base=cv2.GaussianBlur(rng.integers(0,256,(96,160,3),dtype=np.uint8),(5,5),.7)
  def sample(dx):return tuple(cv2.warpAffine(base,np.float32([[1,0,t*dx],[0,1,t*dx/2]]),(160,96),borderMode=cv2.BORDER_REPLICATE) for t in [-2,-1,0,.5])
  samples=[sample(i) for i in [0,2,4,8,-6,10]]
  model,info=train([data(s) for s in samples[:3]],[data(s) for s in samples[3:4]],2)
  result=compare(model,samples[4:]);assert all(np.isfinite(v) for m in result.values() for v in m.values());print('End-to-end smoke passed',result);return
 cache=root/'video-cache'
 sources={n:cache/p for n,p in [('BudgetCuts-playing','Playing120.mp4'),('BudgetCuts-standing','Standing120.mp4'),('Freedoom','Freedoom.webm'),('0AD','0AD.webm')]}
 meta={n:probe(p) for n,p in sources.items()};assert all(abs(meta[n][0]-(120 if n.startswith('BudgetCuts') else 60))<.1 for n in sources)
 assert all(meta[n][1]>82 for n in sources)
 trainrows=[];valrows=[]
 for n,p in sources.items():
  fps=meta[n][0]
  for start in [30,35,40,45,50,55]:trainrows.extend(data(s) for s in read_samples(p,start,fps,(640,360),30,4))
  for start in [60,65]:valrows.extend(data(s) for s in read_samples(p,start,fps,(640,360),30,4))
  print('Prepared',n,len(trainrows),len(valrows),flush=True)
 model,info=train(trainrows,valrows,400)
 del trainrows,valrows
 torch.save({'state_dict':model.state_dict(),'training':info},out/'Round1016-research.pt')
 report={'training':info,'training_count':96,'validation_count':32,'parameters':sum(p.numel() for p in model.parameters()),'1080p_30_to_60':{},'1080p_60_to_120':{},'notes':'Independent time ranges within reused recordings, not unseen games. RGB full-resolution metrics on 48 future frames at 30 to 60 and 24 at 60 to 120. Quarter-size DIS motion and learned fusion, full-resolution reconstruction; CPU implementation only, no GPU timing or direct Surge execution. Last frame is a diagnostic only. 120 fps does not supervise 320 fps.'}
 for n,p in sources.items():
  fps=meta[n][0];results=[]
  for start in [72,76,80]:
   m=compare(model,read_samples(p,start,fps,(1920,1080),30,4));results.append(m);print('1080p 30->60',n,start,m,flush=True)
  report['1080p_30_to_60'][n]={k:mean([r[k] for r in results]) for k in results[0]}
  if fps>100:
   results=[compare(model,read_samples(p,start,fps,(1920,1080),60,4)) for start in [72,76,80]]
   report['1080p_60_to_120'][n]={k:mean([r[k] for r in results]) for k in results[0]}
  (out/'report-1016.json').write_text(json.dumps(report,indent=2))
 print(json.dumps(report,indent=2),flush=True)

if __name__=='__main__':
 p=argparse.ArgumentParser();p.add_argument('--smoke',action='store_true');run(p.parse_args().smoke)
