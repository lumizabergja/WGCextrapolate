import argparse,json,pathlib,subprocess,time
import numpy as np, cv2, torch
from torchvision.models.optical_flow import raft_small,Raft_Small_Weights
from student_1017 import Student,features,teacher_label,objective,warp,resize_flow
from benchmark_motion_1015 import read_samples,score,mean,probe
from trajectory import prepare,predict
torch.set_num_threads(3)
root=pathlib.Path.cwd();out=root/'motion-results';out.mkdir(exist_ok=True)
def img(a):return torch.from_numpy(a.copy()).permute(2,0,1).float()[None]/255
def rows(samples,teacher,tf,h=.5):
    ans=[]
    for a,b,c,t in samples:
        x,f=features(a,b,c); cc,tt=img(c),img(t)
        if teacher is not None: y,w=teacher_label(teacher,tf,cc,tt)
        else:y=torch.zeros(1,2,136,240);w=torch.zeros(1,1,136,240)
        ans.append((x[None],f[None],cc,tt,y,w,h))
    return ans

def read_h(path,second,fps,input_fps,h,n=4):
    stride=round(fps/input_fps);offset=round(stride*h);assert abs(offset/stride-h)<1e-6
    centers=[2*stride+i*round(fps*.45) for i in range(n)]
    ids=[[i-2*stride,i-stride,i,i+offset] for i in centers]; wanted=sorted(set(sum(ids,[])))
    expr='+'.join(f'eq(n,{i})' for i in wanted)
    vf=f"select='{expr}',scale=640:360:force_original_aspect_ratio=increase:flags=area,crop=640:360"
    raw=subprocess.check_output(['ffmpeg','-nostdin','-v','error','-ss',str(second),'-i',str(path),'-map','0:v:0','-vf',vf,'-frames:v',str(len(wanted)),'-fps_mode','passthrough','-threads','1','-pix_fmt','rgb24','-f','rawvideo','-'])
    frames=np.frombuffer(raw,np.uint8).reshape(-1,360,640,3);assert len(frames)==len(wanted)
    lookup=dict(zip(wanted,frames));return [tuple(lookup[i] for i in ix) for ix in ids]

def validation(net,data):
    net.eval();v=[]
    with torch.no_grad():
        for x,f,c,t,y,w,h in data:
            l,mae,_=objective(net,x,f,c,t,y,torch.zeros_like(w),h)
            v.append([float(l),float(mae)])
    return dict(zip(['objective','moving_weighted_mae'],map(float,np.mean(v,axis=0))))

def train(data,val,distill,steps):
    torch.manual_seed(1017);rng=np.random.default_rng(1017)
    net=Student();opt=torch.optim.AdamW(net.parameters(),lr=.0005,weight_decay=.0001)
    initial=validation(net,val);best=initial;state={k:v.clone() for k,v in net.state_dict().items()};beststep=0
    for step in range(1,steps+1):
        net.train();x,f,c,t,y,w,h=data[int(rng.integers(len(data)))]
        l,_,_=objective(net,x,f,c,t,y,w if distill else torch.zeros_like(w),h)
        opt.zero_grad();l.backward();assert all(torch.isfinite(v.grad).all() for v in net.parameters())
        torch.nn.utils.clip_grad_norm_(net.parameters(),1.);opt.step()
        if step%30==0 or step==steps:
            m=validation(net,val);print('Teacher',distill,'step',step,'validation',m,flush=True)
            if m['objective']<best['objective']:best=m;beststep=step;state={k:v.clone() for k,v in net.state_dict().items()}
        if step==steps//2:
            for g in opt.param_groups:g['lr']=.00015
    net.load_state_dict(state)
    return net.eval(),{'distill':distill,'initial':initial,'best':best,'best_step':beststep,'steps':steps}

def compare(models,samples):
    ans={}
    for a,b,c,t in samples:
        def add(k,p):ans.setdefault(k,[]).append(score(p,t,c))
        add('last_frame',c); x,f=features(a,b,c);cc=img(c)
        def rgb(z):return np.rint(z[0].permute(1,2,0).numpy()*255).clip(0,255).astype(np.uint8)
        with torch.no_grad():
            add('fixed_grid_constant',rgb(warp(cc,resize_flow(f[None]*.5,cc.shape[-2:]))))
            for k,net in models.items():add(k,rgb(net(x[None],f[None],cc)))
        e=prepare(a,b,c,1.,'medium')
        add('round1015',predict(c,e,.5,'inverse_full'));add('full_constant',predict(c,e,.5,'constant'))
    return {k:mean(v) for k,v in ans.items()}

def smoke():
    rng=np.random.default_rng(17);im=rng.integers(0,256,(192,320,3),dtype=np.uint8)
    def sample(d):return tuple(cv2.warpAffine(im,np.float32([[1,0,i*d],[0,1,i*d/2]]),(320,192),borderMode=cv2.BORDER_REPLICATE) for i in [-2,-1,0,.5])
    tf=Raft_Small_Weights.DEFAULT.transforms();teacher=raft_small(weights=None).eval()
    data=rows([sample(3)],teacher,tf);val=rows([sample(4)],None,tf)
    net,info=train(data,val,True,2); x,f=features(im,im,im); c=img(im)
    assert torch.equal(net(x[None],f[None],c),c)
    m=compare({'student':net},[sample(5)]);assert all(np.isfinite(v) for r in m.values() for v in r.values())
    print('Functional smoke passed (random teacher, no accuracy claim)',m,flush=True)

def run():
    cache=root/'video-cache';sources={n:cache/p for n,p in [('BudgetCuts-playing','Playing120.mp4'),('BudgetCuts-standing','Standing120.mp4'),('Freedoom','Freedoom.webm'),('0AD','0AD.webm')]}
    meta={n:probe(p) for n,p in sources.items()};assert all(abs(meta[n][0]-(120 if n.startswith('BudgetCuts') else 60))<.1 and meta[n][1]>82 for n in sources)
    weights=Raft_Small_Weights.DEFAULT;teacher=raft_small(weights=weights).eval();tf=weights.transforms()
    print('Pretrained teacher loaded',weights,flush=True)
    trainrows=[];valrows=[]
    for n,p in sources.items():
        fps=meta[n][0]
        for idx,start in enumerate([30,35,40,45,50,55]):
            h=[.25,.5,.75,.25,.5,.75][idx] if fps>100 else .5
            trainrows.extend(rows(read_h(p,start,fps,30,h),teacher,tf,h))
            print('Teacher labels',n,start,len(trainrows),flush=True)
        if fps>100:
            trainrows.extend(rows(read_h(p,57,fps,60,.5),teacher,tf))
        for start in [60,65]:valrows.extend(rows(read_h(p,start,fps,30,.5),None,tf))
    del teacher
    models={};info={}
    for name,distill in [('student_no_teacher',False),('student_distilled',True)]:
        models[name],info[name]=train(trainrows,valrows,distill,300)
    chosen=min(info,key=lambda k:info[k]['best']['objective'])
    torch.save({'state_dict':models[chosen].state_dict(),'selection':chosen,'training':info},out/'Round1017-research.pt')
    del trainrows,valrows
    report={'teacher':str(weights),'training':info,'selected_by_validation':chosen,'parameters':sum(p.numel() for p in models[chosen].parameters()),'training_count':104,'validation_count':32,'1080p_30_to_60':{},'1080p_60_to_120':{},'new_time_range_tests':{},'notes':'Causal student receives only three past/current images and past DIS flow, RAFT sees future targets only during training. Fixed 240x136 motion grid, full-size output. Teacher confidence masks occlusions; no explicit disocclusion synthesis. CPU experiment, no NVOFA/CUDA integration, no actual Surge execution, same recordings as prior rounds; new time ranges only, not independent unseen games. 120 FPS source cannot directly validate 320 FPS. Last-frame copy diagnostic only.'}
    for n,p in sources.items():
        fps=meta[n][0]
        m=[compare(models,read_samples(p,start,fps,(1920,1080),30,4)) for start in [72,76,80]]
        report['1080p_30_to_60'][n]={k:mean([r[k] for r in m]) for k in m[0]}
        if fps>100:
            m=[compare(models,read_samples(p,start,fps,(1920,1080),60,4)) for start in [72,76,80]]
            report['1080p_60_to_120'][n]={k:mean([r[k] for r in m]) for k in m[0]}
        else:
            m=[compare(models,read_samples(p,start,fps,(1920,1080),30,4)) for start in [95,105]]
            report['new_time_range_tests'][n]={k:mean([r[k] for r in m]) for k in m[0]}
        (out/'report-1017.json').write_text(json.dumps(report,indent=2));print('1080p done',n,flush=True)
    print(json.dumps(report,indent=2),flush=True)

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--smoke',action='store_true');a=p.parse_args();smoke() if a.smoke else run()
