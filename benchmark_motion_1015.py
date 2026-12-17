import json, pathlib, subprocess, time
import numpy as np
import cv2
from fractions import Fraction
from trajectory import MODES,prepare,predict
root=pathlib.Path.cwd(); cache=root/'video-cache'; out=root/'motion-results'
cache.mkdir(exist_ok=True);out.mkdir(exist_ok=True)

def probe(path):
    x=json.loads(subprocess.check_output(['ffprobe','-v','error','-select_streams','v:0','-show_entries','stream=avg_frame_rate,width,height,duration:format=duration','-of','json',str(path)])); s=x['streams'][0]
    dur=s.get('duration')
    if not dur or dur=='N/A':dur=x['format']['duration']
    return float(Fraction(s['avg_frame_rate'])),float(dur)

def read_samples(path,second,fps,size,input_fps,n=4):
    w,h=size; step=round(fps/input_fps); assert step>=2 and step%2==0
    centers=[2*step+i*round(fps*.45) for i in range(n)]
    ids=[[i-2*step,i-step,i,i+step//2] for i in centers]; wanted=sorted(set(sum(ids,[])))
    expr='+'.join(f'eq(n,{i})' for i in wanted)
    vf=f"select='{expr}',scale={w}:{h}:force_original_aspect_ratio=increase:flags=area,crop={w}:{h}"
    raw=subprocess.check_output(['ffmpeg','-nostdin','-v','error','-ss',str(second),'-i',str(path),'-map','0:v:0','-vf',vf,'-frames:v',str(len(wanted)),'-fps_mode','passthrough','-threads','1','-pix_fmt','rgb24','-f','rawvideo','-'])
    frames=np.frombuffer(raw,np.uint8).reshape(-1,h,w,3); assert len(frames)==len(wanted),(path,len(frames),len(wanted))
    lookup=dict(zip(wanted,frames));return [tuple(lookup[i] for i in ix) for ix in ids]

def score(p,t,c):
    p,t,c=[x.astype(np.float32)/255 for x in (p,t,c)]
    d=p-t; mse=float(np.mean(d*d)); mae=float(np.mean(np.abs(d)))
    blur=lambda x:cv2.GaussianBlur(x,(11,11),1.5)
    a,b=blur(p),blur(t); va=blur(p*p)-a*a;vb=blur(t*t)-b*b;cov=blur(p*t)-a*b
    s=((2*a*b+.0001)*(2*cov+.0009))/((a*a+b*b+.0001)*(va+vb+.0009))
    edge=lambda x:np.abs(cv2.Laplacian(x,cv2.CV_32F,ksize=1)).mean(2)
    motion=np.abs(t-c).mean(2)>.02; pe,te=edge(p),edge(t)
    return {'mae':mae,'psnr':-10*np.log10(max(mse,1e-12)),'ssim':float(s[5:-5,5:-5].mean()),'moving_edge_mae':float(np.abs(pe-te)[motion].mean()) if motion.any() else 0.,'moving_mae':float(np.abs(d)[motion].mean()) if motion.any() else 0.}

def mean(rows):return {k:float(np.mean([r[k] for r in rows])) for k in rows[0]}

def compare(samples,configs,selected=None):
    allrows={}; timings={}
    for a,b,c,t in samples:
        allrows.setdefault('last_frame',[]).append(score(c,t,c))
        for scale,preset in configs:
            tick=time.perf_counter();e=prepare(a,b,c,scale,preset); analysis=(time.perf_counter()-tick)*1000
            modes=MODES if selected is None else selected[(scale,preset)]
            for mode in modes:
                name=f'{scale:g}_{preset}_{mode}';tick=time.perf_counter();p=predict(c,e,.5,mode);ms=(time.perf_counter()-tick)*1000
                allrows.setdefault(name,[]).append(score(p,t,c));timings.setdefault(name,[]).append([analysis,ms])
    return {k:{**mean(v),**({'cpu_analysis_ms_median':float(np.median(np.array(timings[k])[:,0])),'cpu_placement_ms_median':float(np.median(np.array(timings[k])[:,1]))} if k in timings else {})} for k,v in allrows.items()}

def run():
    playing=cache/'Playing120.mp4';standing=cache/'Standing120.mp4'
    assert playing.stat().st_size==114278860 and standing.stat().st_size==38854333,'Verified video cache missing; no automatic full dataset download'
    sources={'BudgetCuts-playing':playing,'BudgetCuts-standing':standing,'Freedoom':cache/'Freedoom.webm','0AD':cache/'0AD.webm'}
    urls={'Freedoom':'https://upload.wikimedia.org/wikipedia/commons/3/3e/Freedoom_-_Short_gameplay.webm','0AD':'https://upload.wikimedia.org/wikipedia/commons/1/13/Gameplay_0_A.D._Alpha_26_Han_in_Tarimbecken_20221002_Teil_3_von_3.webm'}
    for name,url in urls.items():
        p=sources[name]
        if not p.exists():
            temp=p.with_suffix('.part');subprocess.run(['curl','-fL','--retry','1','--connect-timeout','20','--max-time','600','-o',str(temp),url],check=True);temp.rename(p)
    meta={n:probe(p) for n,p in sources.items()}; print('Verified source metadata',meta,flush=True)
    assert all(abs(meta[n][0]-120)<.01 for n in ['BudgetCuts-playing','BudgetCuts-standing'])
    assert all(abs(meta[n][0]-60)<.1 for n in ['Freedoom','0AD'])
    configs=[(.25,'medium'),(.5,'medium'),(.5,'fast'),(1.,'medium')]
    val=[]
    for t in [19,21]:val.extend(read_samples(playing,t,120,(320,192),60,n=4))
    results=compare(val,configs); ranked=sorted((k for k in results if k!='last_frame'),key=lambda k:results[k]['mae']); winner=ranked[0]; print('Validation winner',winner,results[winner],flush=True)
    scale,preset,mode=winner.split('_',2);scale=float(scale)
    chosen={(scale,preset):list(dict.fromkeys([mode,'constant','adaptive']))}
    tests={}; counts={}
    for name,path in sources.items():
        fps,duration=meta[name]; input_fps=30
        starts=[26] if name=='BudgetCuts-playing' else [5,12,20]
        starts=[x for x in starts if x+3<duration]; assert starts,(name,duration)
        clip_results=[]
        for t in starts:
            samples=read_samples(path,t,fps,(1920,1080),input_fps,n=4)
            clip_results.append(compare(samples,list(chosen),chosen))
            print('1080p clip',name,t,clip_results[-1],flush=True)
        tests[name]={k:mean([x[k] for x in clip_results]) for k in clip_results[0]};counts[name]=len(starts)*4
    high={}
    for name in ['BudgetCuts-playing','BudgetCuts-standing']:
        samples=read_samples(sources[name],26 if name.endswith('playing') else 12,120,(1920,1080),60,n=4)
        high[name]=compare(samples,list(chosen),chosen)
    report={'selected':winner,'validation_320x192_60_to_120':results,'1080p_30_to_60':tests,'1080p_60_to_120':high,'test_counts':counts,'source_metadata':meta,'source_urls':{**urls,'BudgetCuts':'https://doi.org/10.5281/zenodo.15827442'},'notes':'Offline CPU geometry search; no neural training, no Surge execution or GPU performance. Cropped/resized source RGB to 1920x1080, no output image downscaling; clips are different from Surge published benchmark. 0AD and Freedoom were used in earlier model experiments but not this selection. 4 samples per clip, not continuous video. Timing CPU only. Same-frame repetition baseline is diagnostic only, not an allowed live fallback.'}
    (out/'report-1015.json').write_text(json.dumps(report,indent=2));print(json.dumps(report,indent=2),flush=True)

if __name__=='__main__':run()
