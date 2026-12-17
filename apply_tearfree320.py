from pathlib import Path
import re
root=Path('FG/Source')
def edit(s,old,new):
    assert s.count(old)==1,(old,s.count(old))
    return s.replace(old,new)
p=root/'controls.inl';s=p.read_text()
s=edit(s,'EnableWindow(neuralToggle,!active);','')
s=edit(s,'bool nn=neuralToggle&&SendMessageW(neuralToggle,BM_GETCHECK,0,0)==BST_CHECKED;','')
s=edit(s,'rate1000=(fallback||nn)?320000:int(hz*1000+.5);','rate1000=320000;')
s=edit(s,'current.mode|(SendMessageW(neuralToggle,BM_GETCHECK,0,0)==BST_CHECKED?256:0)','current.mode|256')
s,n=re.subn(r'        neuralToggle=CreateWindowExW[^\n]*\n','',s);assert n==1
s=edit(s,'||!neuralToggle','')
s=edit(s,'        SendMessageW(neuralToggle,BM_SETCHECK,BST_CHECKED,0);\n','')
s=edit(s,'        case 114:resolve(true);return 0;\n','')
s=s.replace('FG V1   |   Global 1x1 R3 Frozen 320','FG V1   |   Low-latency 320')
p.write_text(s,encoding='utf8',newline='\n')
p=root/'ui.h';s=p.read_text()
s=edit(s,',neuralToggle{}','')
s=edit(s,'(fallback||SendMessageW(neuralToggle,BM_GETCHECK,0,0)==BST_CHECKED)?L"Target":L"Auto"','L"Target"')
assert s.count('bool nn=SendMessageW(neuralToggle,BM_GETCHECK,0,0)==BST_CHECKED;')==2
s=s.replace('bool nn=SendMessageW(neuralToggle,BM_GETCHECK,0,0)==BST_CHECKED;','constexpr bool nn=true;')
s=edit(s,'    move(neuralToggle,25,160,462,30);SendMessageW(neuralToggle,WM_SETFONT,(WPARAM)faces[Body],TRUE);','')
s=edit(s,'        box(dc,25,199,462,106,12,surface,line);','        write(dc,L"Frozen model  |  Tearing allowed  |  Latest frame first",26,160,460,30,Note,muted);\n        box(dc,25,199,462,106,12,surface,line);')
assert 'neuralToggle' not in s
p.write_text(s,encoding='utf8',newline='\n')
p=root/'display.h';s=p.read_text()
# Preserve original DXGI tearing capability check, swap-chain flags and immediate present.
assert 'swap->Present(0,flags)' in s
assert 'DXGI_PRESENT_ALLOW_TEARING' in s
# A numeric cap editor; 0 disables the limiter, not frame generation.
p=root/'controls.inl';s=p.read_text()
s=edit(s,'    rate1000=320000;\n','')
s=edit(s,'void resolve(bool force=false){','''void readCap(){
    wchar_t value[12]{};
    int n=GetWindowTextW(capEdit,value,12);
    if(n<=0)return;
    int cap=0;
    for(int i=0;i<n;i++){if(value[i]<L'0'||value[i]>L'9')return;cap=10*cap+int(value[i]-L'0');if(cap>2000)return;}
    rate1000=cap*1000;
    if(session.data)session.data->hz1000=rate1000;
    InvalidateRect(ui,nullptr,FALSE);
}
void resolve(bool force=false){''')
s=edit(s,'        if(!picker||!refresh||!start||!stop)return -1;','''        capEdit=CreateWindowExW(WS_EX_CLIENTEDGE,L"EDIT",L"320",WS_CHILD|WS_VISIBLE|WS_TABSTOP|ES_NUMBER|ES_CENTER|ES_AUTOHSCROLL,0,0,1,1,w,(HMENU)(INT_PTR)115,GetModuleHandleW(nullptr),nullptr);
        if(!picker||!refresh||!start||!stop||!capEdit)return -1;
        SendMessageW(capEdit,EM_SETLIMITTEXT,4,0);''')
s=edit(s,'    case WM_COMMAND:\n','''    case WM_COMMAND:
        if(LOWORD(a)==115&&HIWORD(a)==EN_CHANGE){readCap();return 0;}
        if(LOWORD(a)==115&&HIWORD(a)==EN_KILLFOCUS){
            SetWindowTextW(capEdit,std::to_wstring(rate1000/1000).c_str());return 0;
        }
''')
p.write_text(s,encoding='utf8',newline='\n')
p=root/'ui.h';s=p.read_text()
s=edit(s,'HWND ui{},picker{},refresh{},start{},stop{};','HWND ui{},picker{},refresh{},start{},stop{},capEdit{};')
s=edit(s,'swprintf(rate,72,L"%ls   %d Hz",L"Target",int(rate1000/1000.+.5));','if(rate1000==0)swprintf(rate,72,L"Uncapped");else swprintf(rate,72,L"Cap   %d FPS",rate1000/1000);')
s=edit(s,'write(dc,L"Frozen model  |  Tearing allowed  |  Latest frame first",26,160,460,30,Note,muted);','write(dc,L"Output cap (FPS)  |  0 = off",26,160,330,30,Body,ink);')
s=edit(s,'    move(picker,25,109,341,44);move(refresh,376,109,111,44);','    move(picker,25,109,341,44);move(refresh,376,109,111,44);\n    move(capEdit,376,160,111,30);SendMessageW(capEdit,WM_SETFONT,(WPARAM)faces[Body],TRUE);')
p.write_text(s,encoding='utf8',newline='\n')
# The cap is the only time-based admission delay. No phase-lock, minimum
# hard-coded 2.4 ms spacing, or generated-only hold. DXGI still gates queue depth.
p=root/'output_cap.h'
p.write_text('''#pragma once
#include <algorithm>
inline double outputInterval(int milliFps){
    return milliFps>0?1000./std::clamp(milliFps,1000,2000000):0.;
}
inline double outputEligible(double lastSubmit,int milliFps){
    return lastSubmit>0?lastSubmit+outputInterval(milliFps):0.;
}
''',encoding='utf8',newline='\n')
p=root/'neural_loop.h';s=p.read_text()
s=edit(s,'#include "neural_clock.h"','#include "neural_clock.h"\n#include "output_cap.h"')
s=edit(s,'NeuralClock clock;NeuralBudget budget;','NeuralBudget budget;')
s=edit(s,'clock.reset(focusAfter);','')
a=s.index('    auto admit=[&](double deadline){')
b=s.index('    SetThreadPriority(',a)
s=s[:a]+'''    auto eligible=[&](){return outputEligible(lastSubmit,state.hz1000.load());};
    auto freshReal=[&](){return pump.mailbox.pending()&&(!have||(readyAnalysis()&&readyEndpoint()));};
    bool preempted=false, lastWasReal=false;
    unsigned long long generatedIssues=0,forcedGenerated=0;
    auto admit=[&](bool real){
        // Both frame types share the same cap and immediate DXGI admission.
        // Finish the chosen fresh reconstruction; capture cannot cancel it.
        const double began=secondsNow();
        while(running()){
            const double now=secondsNow(),due=eligible();
            if(now>=due){
                DWORD rc=WaitForSingleObject(display.available.value,0);
                if(rc==WAIT_OBJECT_0)return true;
                if(rc!=WAIT_TIMEOUT)throw std::runtime_error("DXGI frame wait failed");
                if(now>std::max(began,due)+.050){++admissionTimeout;return false;}
            }
            timer.idle(now+.00007,pump.wake.value);
        }
        ++focusInterrupted;return false;
    };
    auto submit=[&](Surface& picture,double& submitted,bool real){
        if(!admit(real))return false;
        double begin=secondsNow();bool ok=display.present(picture,submitted);
        presentTimes.add(secondsNow()-begin);if(!ok)++presentRejected;return ok;
    };
'''+s[b:]
a=s.index('        if(!have)clock.reset(')
b=s.index('        if(pump.mailbox.pending()',a)
s=s[:a]+'''        // Re-evaluate the live cap while waiting; issue generation early
        // enough for its GPU cost, never reserve an artificial output slot.
        while(running()){
            double now=secondsNow(),due=eligible();
            double lead=freshReal()?0.:budget.issueLead();
            if(now>=due-lead)break;
            timer.idle(std::min(due-lead,now+.001),pump.wake.value);
        }
        if(!running())continue;
        const double deadline=std::max(secondsNow(),eligible());
        collect(0);collect(1);bool ok=false;preempted=false;
        const double interval=outputInterval(state.hz1000.load());
        const bool roomForExtra=interval==0. || (gap>.0005 && gap>interval*1.25);
        const bool reserveExtra=have&&lastWasReal&&roomForExtra&&freshReal()&&(freeSurface(0)||freeSurface(1));
        if(reserveExtra)++forcedGenerated;
'''+s[b:]
s=edit(s,'submit(*src,deadline,submitted)','submit(*src,submitted,true)')
s=edit(s,'submit(dst,deadline,submitted)','submit(dst,submitted,false)')
s=edit(s,'float amount=float(std::max(0.,(deadline-shownAt)/frameGap));','float amount=float(std::max(.000001,(std::max(deadline,secondsNow()+budget.issueLead())-shownAt)/frameGap));')
a=s.index('        double now=secondsNow();int skipped=clock.advance(now);')
b=s.index('\n    }',a)
s=s[:a]+'''        double now=secondsNow();
        if(!ok&&!preempted){++stats.data.cancelled;++missedTotal;budget.pressure(now);timer.idle(now+.00007,pump.wake.value);}
        else if(ok)budget.delivered();
        state.heartbeat=GetTickCount64();stats.update(state,now,pump.mailbox.replaced.load());'''+s[b:]
assert 'clock.advance(' not in s and 'clock.target(' not in s and 'clock.expired(' not in s and 'flow.neural->renderScaled(' in s and 'cuEventRecord(anchorReady,flow.direct)' in s
assert 'matchForecast' not in s and 'enableLearning' not in s
s=s.replace('Global1x1-R3-frozen320.log.txt','Global1x1-R3-dynamic-cap.log.txt')
p.write_text(s,encoding='utf8',newline='\n')
p=Path('FG/START-HERE.txt');s=p.read_text();p.write_text(s+'\nOutput cap: default 320 FPS; enter 0 to turn off the limiter, or 1-2000 FPS. Applies immediately during gameplay. VSync off, DXGI tearing allowed when supported. Both real and generated frames submitted as soon as cap and DXGI permit; no training or model toggle. Actual FPS depends on hardware.\n',encoding='utf8')
print('Dynamic cap and immediate presentation source checks PASS')

# Final anti-starvation pass: no cancellation after issuing a prediction,
# reserve one generated opportunity after a real frame when source cadence
# leaves output headroom. Preserve all ownership fences and weights.
p=root/'neural_loop.h';s=p.read_text()
s=edit(s,'if(pump.mailbox.pending()&&(!have||(readyAnalysis()&&readyEndpoint())))','if(!reserveExtra&&pump.mailbox.pending()&&(!have||(readyAnalysis()&&readyEndpoint())))')
s=edit(s,'recordSubmit(submitted);++realTotal;','recordSubmit(submitted);lastWasReal=true;++realTotal;')
s=edit(s,'recordSubmit(submitted);++stats.data.extra;','recordSubmit(submitted);lastWasReal=false;++stats.data.extra;')
s=edit(s,'flow.neural->renderScaled(cap.color[current],ptr,amount,renderMode==1,work);','++generatedIssues;flow.neural->renderScaled(cap.color[current],ptr,amount,renderMode==1,work);')
s=edit(s,'lastSubmit=0;budget.reset(focusAfter);','lastSubmit=0;lastWasReal=false;budget.reset(focusAfter);')
s=edit(s,'            fprintf(f,"Frozen weights:', '            fprintf(f,"Generated reconstruction issues: %llu\\nReserved generated opportunities: %llu\\n",generatedIssues,forcedGenerated);\n            fprintf(f,"Frozen weights:')
assert 'if(!real&&freshReal())' not in s
assert 'matchForecast' not in s and 'enableLearning' not in s and 'saveLearning' not in s
p.write_text(s,encoding='utf8',newline='\n')
# Strip legacy neural training kernels from device compilation, while
# preserving the separate CPU-only implementation used by old offline tests.
p=root/'global_live_host.h';s=p.read_text()
s=edit(s,'    void discardForecast(){} void captureForecast(double,double){} bool matchForecast(double,double,bool){return false;}\n','')
s=edit(s,'    void prepare(CUdeviceptr color,bool cont,bool train=false,double gap=0){\n        (void)train;','    void prepare(CUdeviceptr color,bool cont,double gap=0){\n        ')
p.write_text(s,encoding='utf8',newline='\n')
p=root/'neural_loop.h';s=p.read_text();s=edit(s,'flow.neural->prepare(cap.color[current],cont,false,gap)','flow.neural->prepare(cap.color[current],cont,gap)');p.write_text(s,encoding='utf8',newline='\n')
p=root/'neural.cuh';s=p.read_text()
a=s.index('// Online learning: cache only')
b=s.index('// Same final-head computation',a)
s=s[:a]+s[b:]
a=s.index('NDEV float nnLearnPixel(')
b=s.index('// Conservative, game-independent stationary pixel protection.',a)
s=s[:a]+s[b:]
assert 'nnLearnCache' not in s and 'nnLearnUpdate' not in s
p.write_text(s,encoding='utf8',newline='\n')
p=root/'compile_gpu.py';s=p.read_text()
s=edit(s,",'nnLearnCache','nnLearnUpdate'","")
p.write_text(s,encoding='utf8',newline='\n')
print('Anti-starvation and frozen runtime checks PASS')
