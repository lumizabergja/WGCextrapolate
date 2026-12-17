import argparse,json,pathlib,time
import numpy as np,torch
from torch.nn import functional as F
from torchvision.models.optical_flow import raft_small,Raft_Small_Weights
from fg_mobile_1018 import Mobile,loss,warp,resize_flow
from student_1017 import teacher_label
from train_motion_1017 import read_h
from benchmark_motion_1015 import read_samples,score,mean,probe
from trajectory import prepare,predict
torch.set_num_threads(3)
root=pathlib.Path.cwd();out=root/'motion-results';out.mkdir(exist_ok=True)
def img(a):return torch.from_numpy(a.copy()).permute(2,0,1).float()[None]/255
def row(sample,teacher,tf,h):
    _,b,c,t=sample;b,c,t=map(img,(b,c,t))
    if teacher is None:
        z=torch.zeros(1,2,16,16);w=torch.zeros(1,1,16,16);return b,c,t,z,z,w,w,h
    past,pc=teacher_label(teacher,tf,b,c);future,fc=teacher_label(teacher,tf,c,t)
    return b,c,t,past,future,pc,fc,h

def synthetic(c,rng):
    c=F.interpolate(c,(192,320),mode='area');h=float(rng.choice([.25,.5,.75,1.]))
    v=c.new_tensor(rng.uniform(-20,20,2))[None,:,None,None].expand(1,2,192,320).clone()
    b=warp(c,-v);t=warp(c,v*h)
    yy,xx=torch.meshgrid(torch.arange(192),torch.arange(320),indexing='ij')
    def inside(d):return ((xx+d[:,0]>=0)&(xx+d[:,0]<=319)&(yy+d[:,1]>=0)&(yy+d[:,1]<=191))[:,None].float()
    return b,c,t,v,v*h,inside(v),inside(v*h),h

def validation(net,rows):
    net.eval();a=[]
    with torch.no_grad():
        for b,c,t,p,d,pc,fc,h in rows:
            _,q=loss(net,b,c,t,p,d,pc,fc,h);a.append(float(q))
    return float(np.mean(a))
def train(data,val,presteps,steps):
    torch.manual_seed(1018);rng=np.random.default_rng(1018)
    net=Mobile();opt=torch.optim.AdamW(net.parameters(),lr=.0006,weight_decay=.0001)
    initial=validation(net,val);best=initial;state={k:v.clone() for k,v in net.state_dict().items()};beststep=0
    print('Untrained validation',initial,flush=True)
    for step in range(1,presteps+steps+1):
        net.train();r=data[int(rng.integers(len(data)))];r=synthetic(r[1],rng) if step<=presteps else r
        l,_=loss(net,*r);opt.zero_grad();l.backward();assert all(v.grad is not None and torch.isfinite(v.grad).all() for v in net.parameters())
        torch.nn.utils.clip_grad_norm_(net.parameters(),1.);opt.step()
        if step in [presteps,presteps+steps//2]:
            for g in opt.param_groups:g['lr']=.0003 if step==presteps else .00012
        if step%40==0 or step==presteps+steps:
            v=validation(net,val);print('Step',step,'validation',v,flush=True)
            if v<best:best=v;beststep=step;state={k:v.clone() for k,v in net.state_dict().items()}
    net.load_state_dict(state)
    return net.eval(),dict(initial=initial,best=best,best_step=beststep,synthetic_steps=presteps,real_steps=steps)

def compare(net,samples):
    results={};timings=[]
    for a,b,c,t in samples:
        def add(k,p):results.setdefault(k,[]).append(score(p,t,c))
        bb,cc=img(b),img(c)
        with torch.no_grad():
            tick=time.perf_counter();e=net.analyze(bb,cc);ms=(time.perf_counter()-tick)*1000
            tick=time.perf_counter();p=net.reconstruct(bb,cc,e,.5);placement=(time.perf_counter()-tick)*1000
            timings.append([ms,placement]);add('fg_mobile',np.rint(p[0].permute(1,2,0).numpy()*255).clip(0,255).astype(np.uint8))
        e=prepare(a,b,c,1.,'medium');add('round1015',predict(c,e,.5,'inverse_full'));add('full_constant',predict(c,e,.5,'constant'))
        e=prepare(a,b,c,.5,'medium');add('half_constant',predict(c,e,.5,'constant'));add('last_frame',c)
    return {k:mean(v) for k,v in results.items()},np.median(timings,axis=0).tolist()

def smoke():
    torch.manual_seed(1018);rng=np.random.default_rng(1018)
    c=torch.rand(1,3,96,160);r=synthetic(c,rng)
    net,info=train([r],[r],1,1)
    with torch.no_grad():
        a=torch.rand(1,3,95,161);e=net.analyze(a,a)
        assert e[0].shape==(1,2,48,81)
        assert torch.equal(net.reconstruct(a,a,e,.5),a)
        assert torch.equal(net.reconstruct(a,a,e,0.),a)
        b=torch.roll(a,3,3);e=net.analyze(b,a)
        for h in [.1875,.375,.5625,.75,.9375]:
            p=net.reconstruct(b,a,e,h);assert p.shape==a.shape and torch.isfinite(p).all()
        assert torch.equal(net(b,a,.5),net.reconstruct(b,a,e,.5))
    print('Smoke passed: gradients, half-grid odd sizes, exact still, cached motion at 60->320 horizons',sum(p.numel() for p in net.parameters()),flush=True)

def run():
    cache=root/'video-cache';sources={n:cache/p for n,p in [('BudgetCuts-playing','Playing120.mp4'),('BudgetCuts-standing','Standing120.mp4'),('Freedoom','Freedoom.webm'),('0AD','0AD.webm')]}
    meta={n:probe(p) for n,p in sources.items()};assert all(abs(meta[n][0]-(120 if n.startswith('BudgetCuts') else 60))<.1 and meta[n][1]>82 for n in sources)
    weights=Raft_Small_Weights.DEFAULT;teacher=raft_small(weights=weights).eval();tf=weights.transforms()
    trainrows=[];valrows=[]
    for n,p in sources.items():
        fps=meta[n][0]
        for i,start in enumerate([30,35,40,45,50,55]):
            h=[.25,.5,.75,1.,.5,.75][i] if fps>100 else [.5,1.,.5,1.,.5,1.][i]
            trainrows.extend(row(s,teacher,tf,h) for s in read_h(p,start,fps,30,h))
            print('Prepared teacher motion and future labels',n,start,len(trainrows),flush=True)
        if fps>100:trainrows.extend(row(s,teacher,tf,.5) for s in read_h(p,57,fps,60,.5))
        for start in [60,65]:valrows.extend(row(s,None,tf,.5) for s in read_h(p,start,fps,30,.5))
    del teacher
    net,info=train(trainrows,valrows,120,400)
    del trainrows,valrows
    torch.save({'state_dict':net.state_dict(),'training':info,'architecture':'FG Mobile reference'},out/'FG-Mobile-1018-research.pt')
    report={'training':info,'teacher':str(weights),'parameters':sum(p.numel() for p in net.parameters()),'training_count':104,'validation_count':32,'1080p_30_to_60':{},'1080p_60_to_120':{},'new_time_range_tests':{},'cpu_timings':{},'notes':'Independent neural motion estimator from two images, no DIS/NVOFA during inference. Half-size largest feature map, native RGB reconstruction. RAFT and future frames training-only; Round1015 and DIS baselines evaluation-only. No Vulkan/CUDA implementation or real GPU timing; no native HUD mask or app integration; no direct Surge execution. Same recordings reused; new temporal intervals not unseen games. 120fps source cannot validate 320fps ground truth. Last-frame comparison diagnostic only.'}
    for n,p in sources.items():
        fps=meta[n][0]
        groups=[('1080p_30_to_60',30,[72,76,80])]
        if fps>100:groups.append(('1080p_60_to_120',60,[72,76,80]))
        else:groups.append(('new_time_range_tests',30,[95,105]))
        for key,base,starts in groups:
            m=[];tim=[]
            for start in starts:
                res,t=compare(net,read_samples(p,start,fps,(1920,1080),base,4));m.append(res);tim.append(t)
                print(key,n,start,res,flush=True)
            report[key][n]={k:mean([r[k] for r in m]) for k in m[0]}
            report['cpu_timings'][key+'/'+n]=dict(zip(['analysis_ms','placement_ms'],np.median(tim,axis=0).tolist()))
            (out/'report-1018.json').write_text(json.dumps(report,indent=2))
    print(json.dumps(report,indent=2),flush=True)
if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--smoke',action='store_true');smoke() if p.parse_args().smoke else run()
