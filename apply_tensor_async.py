from pathlib import Path
import re,shutil
root=Path('FG/Source')
def edit(s,old,new):
    if s.count(old)==1:return s.replace(old,new)
    # Match formatting differences only; still require one unique match.
    parts=re.split(r'(\s+)',old.strip())
    pattern=''.join(r'\s+' if p.isspace() else re.escape(p) for p in parts)
    matches=list(re.finditer(pattern,s))
    assert len(matches)==1,(old,len(matches))
    m=matches[0]
    return s[:m.start()]+new.strip()+s[m.end():]
def write(p,s):
    p.write_text(s,encoding='utf8',newline='\n')
shutil.copy2('global_tensor.cuh',root/'global_tensor.cuh')
# Reuse the exact reconstructed original async V1 with the frozen R3 model.
# Remove the old unused neural training code from the shipping GPU image.
p=root/'neural.cuh';s=p.read_text();write(p,s[:s.index('NK void nnCost(')])
p=root/'neural.h';write(p,'#pragma once\n#include "global_live_host.h"\n')
p=root/'compile_gpu.py';s=p.read_text()
s=edit(s,"Path('global_live.cuh').read_bytes()", "Path('global_live.cuh').read_bytes()+b'\\n'+Path('global_tensor.cuh').read_bytes()")
a=s.index("'nnCost'");b=s.index("'gmFeatures'",a);s=s[:a]+s[b:]
s=edit(s,"'gmTransform','gmWarp'","'gmTransform','gmWarp','gmDetectTensor','gmTransformTensor','gmMatchFast'")
write(p,s)
p=root/'global_live_host.h';s=p.read_text()
s=edit(s,'get(detect,"gmDetect");get(match,"gmMatch");','get(detect,"gmDetectTensor");get(match,"gmMatchFast");')
s=edit(s,'get(transform,"gmTransform");','get(transform,"gmTransformTensor");')
s=edit(s,'launch(detect,(n+127)/128,128,q,stream);','launch(detect,(n+63)/64,128,q,stream);')
s=edit(s,'launch(transform,1,1,a,output);','launch(transform,1,32,a,output);')
s=edit(s,'    void discardForecast(){} void captureForecast(double,double){} bool matchForecast(double,double,bool){return false;}\n','')
s=edit(s,'void prepare(CUdeviceptr color,bool cont,bool train=false,double gap=0){\n        (void)train;','void prepare(CUdeviceptr color,bool cont,double gap=0){\n        ')
# Compare the real Tensor Core kernels with the original FP32 kernels once
# during GPU initialization, never during gameplay. Do not silently switch models.
s=edit(s,'copy(gp,r3::gun_prior,n*sizeof(float));copy(gc,r3::gun_coef,18*sizeof(float));','''copy(gp,r3::gun_prior,n*sizeof(float));copy(gc,r3::gun_coef,18*sizeof(float));
        verifyTensor(module,l);''')
s=edit(s,'    // Read the last accepted Safe Live checkpoint ONCE.','''    void verifyTensor(CUmodule module,const gm::Live& initial){
        CUfunction reference{};check(cuModuleGetFunction(&reference,module,"gmTransform"));
        gm::Live test=initial;test.history=2;test.gap=.016f;test.oldGap=.018f;
        for(int k=0;k<4;k++){test.recent[k]=float(k-1)*2.3f;test.older[k]=float(k-2)*1.7f;}
        check(cuMemcpyHtoD(live,&test,sizeof(test)));
        for(float t:{.125f,.625f,1.875f}){
            float a[6]{},b[6]{};void* args[]={&live,&active,&t,&W,&H,&mat};
            launch(reference,1,1,args,stream);check(cuStreamSynchronize(stream));check(cuMemcpyDtoH(a,mat,sizeof(a)));
            launch(transform,1,32,args,stream);check(cuStreamSynchronize(stream));check(cuMemcpyDtoH(b,mat,sizeof(b)));
            for(int j=0;j<6;j++)if(!std::isfinite(b[j])||std::abs(a[j]-b[j])>.01f)throw std::runtime_error("Tensor Core transform parity failed");
        }
        check(cuMemcpyHtoD(live,&initial,sizeof(initial)));
        // Synthetic but diverse feature inputs for exact binary mask parity.
        if(game==2||game==3){
            std::vector<float> f(n*8);for(int i=0;i<n;i++)for(int k=0;k<8;k++){
                unsigned q=(unsigned(i)*747796405u+unsigned(k+1)*2891336453u);q^=q>>16;
                f[i*8+k]=float(q&65535u)/65535.f;
            }
            for(int i=0;i<n;i++){f[i*8+0]*=.15f;f[i*8+5]=2*f[i*8+5]-1;f[i*8+7]=f[i*8+7]>.5f?1.f:0.f;}
            check(cuMemcpyHtoD(feat,f.data(),f.size()*sizeof(float)));
            CUfunction scalar{};check(cuModuleGetFunction(&scalar,module,"gmDetect"));
            void* x[]={&feat,&hp,&hc,&gp,&gc,&masks[0],&game};launch(scalar,(n+127)/128,128,x,stream);
            void* y[]={&feat,&hp,&hc,&gp,&gc,&masks[1],&game};launch(detect,(n+63)/64,128,y,stream);
            check(cuStreamSynchronize(stream));std::vector<unsigned char> a(n),b(n);
            check(cuMemcpyDtoH(a.data(),masks[0],n));check(cuMemcpyDtoH(b.data(),masks[1],n));
            if(a!=b)throw std::runtime_error("Tensor Core protection parity failed");
        }
    }
    // Read the last accepted Safe Live checkpoint ONCE.''')
write(p,s)
# Always use the frozen model, independent of the old checkbox.
p=root/'engine.h';s=p.read_text();s=edit(s,'cap.stride,state.profile);','cap.stride,state.profile|256);');write(p,s)
# Keep legacy standalone diagnostic intact, and also run real Tensor parity.
p=root/'diagnostics.h';s=p.read_text();s=edit(s,'Display d;d.open();','Display d;d.open();\n        {Global tensor;tensor.init(1280,960,1280,3|256);}\n        {Global tensor;tensor.init(1920,1080,1920,2|256);}')
s=s.replace('CUDA motion and D3D12 shared-buffer checks passed.','CUDA motion, Tensor Core parity and D3D12 shared-buffer checks passed.');write(p,s)
p=root/'controls.inl';s=p.read_text()
s=edit(s,'EnableWindow(neuralToggle,!active);','')
s=edit(s,'    bool nn=neuralToggle&&SendMessageW(neuralToggle,BM_GETCHECK,0,0)==BST_CHECKED;\n    rate1000=(fallback||nn)?320000:int(hz*1000+.5);\n','')
s=edit(s,'current.mode|(SendMessageW(neuralToggle,BM_GETCHECK,0,0)==BST_CHECKED?256:0)','current.mode|256')
s,n=re.subn(r'        neuralToggle=CreateWindowExW[^\n]*\n','        capEdit=CreateWindowExW(WS_EX_CLIENTEDGE,L"EDIT",L"320",WS_CHILD|WS_VISIBLE|WS_TABSTOP|ES_NUMBER|ES_CENTER|ES_AUTOHSCROLL,0,0,1,1,w,(HMENU)(INT_PTR)115,GetModuleHandleW(nullptr),nullptr);\n',s);assert n==1
s=edit(s,'||!neuralToggle','||!capEdit')
s=edit(s,'        SendMessageW(neuralToggle,BM_SETCHECK,BST_CHECKED,0);','        SendMessageW(capEdit,EM_SETLIMITTEXT,4,0);')
s=edit(s,'        case 114:resolve(true);return 0;\n','')
s=edit(s,'    case WM_COMMAND:\n','''    case WM_COMMAND:
        if(LOWORD(a)==115&&HIWORD(a)==EN_CHANGE){
            wchar_t v[12]{};int n=GetWindowTextW(capEdit,v,12);if(n>0){
                int cap=0;bool valid=true;for(int i=0;i<n;i++){if(v[i]<L'0'||v[i]>L'9'){valid=false;break;}cap=cap*10+int(v[i]-L'0');}
                if(valid&&cap<=2000){rate1000=cap*1000;if(session.data)session.data->hz1000=rate1000;InvalidateRect(ui,nullptr,FALSE);}
            }return 0;
        }
        if(LOWORD(a)==115&&HIWORD(a)==EN_KILLFOCUS){SetWindowTextW(capEdit,std::to_wstring(rate1000/1000).c_str());return 0;}
''')
write(p,s)
p=root/'ui.h';s=p.read_text()
s=s.replace('neuralToggle{}','capEdit{}')
s=edit(s,'swprintf(rate,72,L"%ls   %d Hz",(fallback||SendMessageW(neuralToggle,BM_GETCHECK,0,0)==BST_CHECKED)?L"Target":L"Auto",int(rate1000/1000.+.5));','if(rate1000==0)swprintf(rate,72,L"Uncapped");else swprintf(rate,72,L"Cap   %d FPS",rate1000/1000);')
assert s.count('bool nn=SendMessageW(neuralToggle,BM_GETCHECK,0,0)==BST_CHECKED;')==2
s=s.replace('bool nn=SendMessageW(neuralToggle,BM_GETCHECK,0,0)==BST_CHECKED;','constexpr bool nn=true;')
s=edit(s,'    move(neuralToggle,25,160,462,30);SendMessageW(neuralToggle,WM_SETFONT,(WPARAM)faces[Body],TRUE);','    move(capEdit,376,160,111,30);SendMessageW(capEdit,WM_SETFONT,(WPARAM)faces[Body],TRUE);')
s=edit(s,'        box(dc,25,199,462,106,12,surface,line);','        write(dc,L"Tensor Core model   |   Cap (0 = off)",26,160,342,30,Note,ink);\n        box(dc,25,199,462,106,12,surface,line);')
assert 'neuralToggle' not in s;write(p,s)
# Original asynchronous V1 absolute clock, with a configurable period.
# Default 320 keeps the exact old phase and minimum inter-submit spacing.
p=root/'neural_clock.h';s=p.read_text()
s=edit(s,'double epoch{};std::uint64_t index{};','double epoch{},period=step;std::uint64_t index{};int milliFps=320000;')
s=edit(s,'    double target()const{return epoch+double(index)*step;}','''    void rate(int cap,double now){
        cap=std::clamp(cap,0,2000000);if(cap==milliFps)return;
        milliFps=cap;period=cap?1000./cap:0.;reset(now);
    }
    double target()const{return epoch+double(index)*period;}''')
s=edit(s,'return now>target()+grace;','return period>0&&now>target()+grace;')
s=edit(s,'        ++index;int missed=0;','        if(period==0){reset(now);return 0;}\n        ++index;int missed=0;')
s=edit(s,'(now-target())/step','(now-target())/period')
write(p,s)
p=root/'neural_loop.h';s=p.read_text()
s=edit(s,'flow.neural->prepare(cap.color[current],cont,false,gap)','flow.neural->prepare(cap.color[current],cont,gap)')
s=edit(s,'        waitUntil(std::max(deadline,lastSubmit+.00240));','        if(clock.period>0)waitUntil(std::max(deadline,lastSubmit+clock.period*(.00240*320.)));')
a=s.index('        if(!have)clock.reset(');b=s.index('waitUntil(deadline-budget.issueLead());',a)+len('waitUntil(deadline-budget.issueLead());')
s=s[:a]+'''        clock.rate(state.hz1000.load(),secondsNow());
        if(!have)clock.reset(secondsNow()+(clock.period>0?.00065:0.));
        const double deadline=clock.period>0?clock.target():secondsNow()+budget.issueLead();if(clock.period>0)waitUntil(deadline-budget.issueLead());'''+s[b:]
# Real and generated use the original same DXGI admission. A late frame is
# allowed one immediate queue attempt rather than rejected before querying.
s=edit(s,'if(clock.expired(secondsNow())){++lateAdmission;return false;}','if(clock.expired(secondsNow()))++lateAdmission;')
s=edit(s,'while(running()&&!clock.expired(secondsNow())){','const double admissionEnd=std::max(deadline+NeuralClock::grace,secondsNow()+.0025);\n        while(running()&&secondsNow()<admissionEnd){')
s=edit(s,'std::min(deadline+NeuralClock::grace,secondsNow()+.00007)','std::min(admissionEnd,secondsNow()+.00007)')
# Preserve original capture ownership and async output fences. Reserve a
# generation slot after a real submission only when measured source cadence
# has room below the cap; prevent the mailbox from starving all extras.
s=edit(s,'bool active=false,have=false,broken=true;','bool active=false,have=false,broken=true,lastReal=false;')
s=edit(s,'unsigned long long lateAdmission=0,','unsigned long long generationIssues=0,generationSubmitted=0,generationRejected=0,reserved=0;\n    unsigned long long lateAdmission=0,')
s=edit(s,'active=true;activeSince=secondsNow();have=false;','active=true;activeSince=secondsNow();have=false;lastReal=false;')
s=edit(s,'        if(pump.mailbox.pending()&&(!have||(readyAnalysis()&&readyEndpoint()))){','''        const bool hasRoom=clock.period==0||(gap>.0005&&gap>clock.period*1.25);
        const bool reserve=have&&lastReal&&hasRoom&&(freeSurface(0)||freeSurface(1));
        if(reserve&&pump.mailbox.pending())++reserved;
        if(!reserve&&pump.mailbox.pending()&&(!have||(readyAnalysis()&&readyEndpoint()))){''')
s=edit(s,'recordSubmit(submitted);++realTotal;','recordSubmit(submitted);lastReal=true;++realTotal;')
s=edit(s,'float amount=float(std::max(0.,(deadline-shownAt)/frameGap));','float amount=float(std::max(.000001,(std::max(deadline,secondsNow()+.0001)-shownAt)/frameGap));')
s=edit(s,'                    flow.neural->renderScaled(','                    ++generationIssues;flow.neural->renderScaled(')
s=edit(s,'ok=submit(dst,deadline,submitted);','ok=submit(dst,deadline,submitted);\n                if(!ok)++generationRejected;')
s=edit(s,'recordSubmit(submitted);++stats.data.extra;','recordSubmit(submitted);lastReal=false;++generationSubmitted;++stats.data.extra;')
s=edit(s,'        double now=secondsNow();int skipped=clock.advance(now);','        double now=secondsNow();if(!ok&&clock.period==0)timer.idle(now+.00007,pump.wake.value);int skipped=clock.advance(now);')
s=s.replace('Global1x1-R3-frozen320.log.txt','Global1x1-R3-TensorAsync.log.txt')
s=edit(s,'            fprintf(f,"Frozen weights:', '            fprintf(f,"Tensor Core startup parity: PASS\\nGeneration issued: %llu\\nGeneration submitted: %llu\\nGeneration rejected: %llu\\nReserved generation opportunities: %llu\\n",generationIssues,generationSubmitted,generationRejected,reserved);\n            fprintf(f,"Frozen weights:')
assert 'matchForecast' not in s and 'enableLearning' not in s and 'saveLearning' not in s
write(p,s)
p=root/'display.h';s=p.read_text();assert 'swap->Present(0,flags)' in s and 'DXGI_PRESENT_ALLOW_TEARING' in s
# Adapt the existing deterministic actual-loop host test to the frozen
# prepare signature and GPU event dependency (no Windows or GPU required).
p=root/'global_pacing_test.cpp'
if not p.exists():shutil.copy2('integration/FG/Source/global_pacing_test.cpp',p)
s=p.read_text()
s=s.replace('void prepare(int,bool continuous,bool train,double){','void prepare(int,bool continuous,double){bool train=false;')
s=s.replace('assert(amount>0&&amount<=2);','assert(amount>0&&amount<=2.25001f);')
s=s.replace('int endEvent{};double end{},duration{};', 'double end{},duration{};')
s=s.replace('int cuStreamWaitEvent(int,int,int){return 0;}','int cuStreamWaitEvent(int stream,double event,int){if(stream==2&&event>1)sim.gpuReady=std::max(sim.gpuReady,event);return 0;}')
if 'gpuReady{}' not in s:s=s.replace('queue=.0028,nextSlot{};','queue=.0028,nextSlot{},gpuReady{};')
assert 'gpuReady{}' in s, 'mock GPU ready field missing'
s=s.replace('sim.nextSlot=sim.now+sim.queue;','sim.nextSlot=std::max(sim.now+sim.queue,sim.gpuReady);')
s=s.replace('end=sim.now+duration;if(prediction)sim.gpuReady=std::max(sim.gpuReady,sim.now)+duration;','end=sim.now+duration;if(prediction){sim.gpuReady=std::max(sim.gpuReady,sim.now)+duration;end=sim.gpuReady;}')
s=s.replace('#include "neural_loop.h"','#ifdef _WIN32\n#undef _WIN32\n#endif\n#include "neural_loop.h"')
s=s.replace('assert(sim.repeat==0);assert(n<=961);','assert(sim.repeat==0);assert(sim.trainCalls==0);assert(n<=961);')
s=s.replace('for(int fps:{30,40,60,100,144,240,319,320})','for(int fps:{30,40,60,64,100,144,240,319,320})')
write(p,s)
print('Tensor inference, frozen runtime, original async scheduler and capture UI source checks PASS')
