from pathlib import Path
import re
root=Path("fg/source")
assets=Path("fg/justflow-original")
def sub(s,a,b):
    assert s.count(a)==1,"synthetic-only anchor mismatch: "+a[:180]
    return s.replace(a,b,1)
def edit(n,f):
    p=root/n;p.write_text(f(p.read_text(encoding="utf-8")),encoding="utf-8")
def cuda(s):
    s=sub(s,"requestedGrid!=2||","requestedGrid!=1||")
    s=sub(s,"init.outGridSize=NV_OF_OUTPUT_VECTOR_GRID_SIZE_2;","init.outGridSize=NV_OF_OUTPUT_VECTOR_GRID_SIZE_1;")
    # No expensive 2x2-specific WMMA refinement on native 1x1.
    return s.replace("2x2 FAST","1x1 FAST").replace("native 2x2 OFA","native 1x1 OFA")
edit("nvof_cuda_bridge.cpp",cuda)
edit("dlss_bridge.cpp",lambda s:sub(s,'if (nvofGrid!=2) throw std::runtime_error("JustFlow FG requires native NvOFA 2x2 FAST.");',
 'if (nvofGrid!=1) throw std::runtime_error("JustFlow FG requires native NvOFA 1x1 FAST.");'))

# Edge-aware vector denoising operates on the 1x1 lattice directly.
# No upsampling: retain the center vector, admit only coherent neighbors
# with similar luma; preserve abrupt boundaries and stationary details.
def fused(s):
    a=s.index(" const float2 q=(float2(id.xy)+.5)*float2(gw,gh)/float2(w,h)/2-.5;")
    b=s.index(" if(length(v)<.5)v=0;",a)
    return s[:a]+r''' const int2 p=clamp(int2(id.xy),int2(0,0),limit);
 const float2 center=ReadFlow(p)/32.;
 const float lum=gcur.Load(int3(p,0));
 float2 sum=center*4.;float weights=4.;
 const int2 offsets[4]={int2(-1,0),int2(1,0),int2(0,-1),int2(0,1)};
 [unroll] for(int k=0;k<4;++k){
     const int2 np=clamp(p+offsets[k],int2(0,0),limit);
     const float2 nv=ReadFlow(np)/32.;
     const float dl=abs(gcur.Load(int3(np,0))-lum);
     const float dv=length(nv-center);
     const float weight=(1-smoothstep(.025,.075,dl))*(1-smoothstep(.75,2.,dv));
     sum+=nv*weight;weights+=weight;
 }
 float2 v=sum/weights;
''' + s[b:]
p=assets/"expand-protect-fused.hlsl"
p.write_text(fused(p.read_text(encoding="utf-8")),encoding="utf-8")
def extrap(s):
    a=s.index('R"CONVERT(')+len('R"CONVERT(');b=s.index(')CONVERT";',a)
    s=s[:a]+fused(s[a:b])+s[b:]
    # In the existing native direct and compute reconstruction, taper
    # synthetic correction at velocity discontinuities and stationary HUD.
    # Preserve the original exact center and manually protected rects.
    for delim in ["JFCOMPUTE","JFDIRECT"]:
        a=s.index('R"'+delim+'(')+len('R"'+delim+'(');b=s.index(')'+delim+'";',a)
        s=s[:a]+guard(s[a:b])+s[b:]
    return s
def guard(s):
    return sub(s,"const float2 candidate=suv+(regional-mouseDelta)/outputSize;",
r'''// Bound region-level corrections at local dense-motion edges.
        const float2 px=1./float2(w,h);
        const float2 m0=duv*float2(w,h);
        const float2 m1=mv.SampleLevel(samp,uv+float2(px.x,0),0);
        const float2 m2=mv.SampleLevel(samp,uv+float2(0,px.y),0);
        const float edge=max(length(m1-m0),length(m2-m0));
        const float trust=1.-smoothstep(1.5,6.,edge);
        const float2 candidate=suv+(regional*trust-mouseDelta)/outputSize;'''.replace("samp,","samp,"))
# Discover the actual sampler spelling from the shader rather than assume.
def guard(s):
    m=re.search(r'mv\.SampleLevel\((\w+),\s*uv,\s*0\)',s)
    assert m,"motion sampler not found"
    sampler=m[1]
    return sub(s,"const float2 candidate=suv+(regional-mouseDelta)/outputSize;",
r'''// Region offsets must not drag motion across object boundaries.
        const float2 px=1./float2(w,h);
        const float2 m0=duv*float2(w,h);
        const float2 m1=mv.SampleLevel(SAMPLER,uv+float2(px.x,0),0);
        const float2 m2=mv.SampleLevel(SAMPLER,uv+float2(0,px.y),0);
        const float edge=max(length(m1-m0),length(m2-m0));
        const float trust=1.-smoothstep(1.5,6.,edge);
        const float2 candidate=suv+(regional*trust-mouseDelta)/outputSize;'''.replace("SAMPLER",sampler))
for name in ["warp-native-center.hlsl","warp-direct-cached.hlsl"]:
    p=assets/name;p.write_text(guard(p.read_text(encoding="utf-8")),encoding="utf-8")
edit("v117_extrapolation.h",extrap)

# Do not increase the recurrent horizon when the raw frame is hidden.
# Constrain dense and local extrapolation separately.
edit("jf_continuous.h",lambda s:sub(sub(sub(s,"LocalHorizonMs=100.f","LocalHorizonMs=45.f"),"std::clamp(elapsedMs,0.,50.)","std::clamp(elapsedMs,0.,25.)"),"return float(std::clamp(elapsedMs,0.,25.)/pairMs);","return float(std::min(1.25,std::clamp(elapsedMs,0.,25.)/pairMs));"))

(root/"jf_synthetic_only.h").write_text(r'''#pragma once
#include <algorithm>
#include <array>
#include <cmath>
namespace jf {
inline bool syntheticOnly=true;
inline bool HiddenAnchorProtected(bool enabled,bool havePair,bool displayed,long long now,long long deadline){
    return enabled&&havePair&&!displayed&&now<deadline;
}
inline bool PresentRaw(bool enabled,bool real){return !enabled||!real;}
inline float SmoothResync(float previous,float next,unsigned count){
    // Smooth correction field, not RGB (no double-image blend).
    // Protect against carrying a large obsolete offset into a new anchor.
    if(count>=2||!std::isfinite(previous)||!std::isfinite(next))return next;
    const float difference=std::clamp(previous-next,-4.f,4.f);
    return next+difference*(count==0?.5f:.25f);
}
}
''',encoding="utf-8")

def main(s):
    s='#include "jf_synthetic_only.h"\n'+s
    s=sub(s,"UINT nvofGrid_{2};","UINT nvofGrid_{1};")
    s=sub(s,"warp=0,grid=2;","warp=0,grid=1;")
    s=sub(s,"warp>1 || grid!=2","warp>1 || grid!=1")
    s=sub(s,"nvofGrid_=2; // Full native GRAY8, 2x2 FAST.","nvofGrid_=1; // Full native GRAY8, 1x1 FAST.")
    s=sub(s,'+L" 2 "+engineStopEventName_;','+L" 1 "+engineStopEventName_;')
    s=s.replace("2x2 FAST","1x1 FAST")
    s=sub(s,'    jf::continuousFrames=GetPrivateProfileIntW(L"ContinuousPrediction",L"enabled",1,mouseIni.c_str())!=0;',
      '''    jf::continuousFrames=GetPrivateProfileIntW(L"ContinuousPrediction",L"enabled",1,mouseIni.c_str())!=0;
    jf::syntheticOnly=GetPrivateProfileIntW(L"SyntheticOnly",L"enabled",1,mouseIni.c_str())!=0;
    if(jf::syntheticOnly)jf::continuousFrames=true;''')
    # Keep original fixed multiplier policy when the option is disabled.
    # Enabled mode schedules an unlimited dynamic stream and uses minStep.
    s=sub(s,"if(multiplier_) { generatedLimit=multiplier_-1;",
      "if(multiplier_&&!jf::syntheticOnly) { generatedLimit=multiplier_-1;")
    s=s.replace("jf::continuousFrames&&!multiplier_","jf::continuousFrames&&(!multiplier_||jf::syntheticOnly)")
    s=sub(s,"bool haveReal=false,flowPending=false,flowResolved=false,priorFlow=false,credit=false;",
      """bool haveReal=false,flowPending=false,flowResolved=false,priorFlow=false,credit=false;
            bool hiddenDisplayed=false;
            LONGLONG hiddenDeadline=0;
            unsigned resyncCount=2;
            std::array<float,24> previousField{},submittedField{},resyncField{};
            bool previousFieldValid=false,submittedFieldValid=false,resyncValid=false;""")
    s=sub(s,"            auto newRealReady=[&]() {",
      """            auto protectHiddenAnchor=[&](){
                LARGE_INTEGER t{};QueryPerformanceCounter(&t);
                return jf::HiddenAnchorProtected(jf::syntheticOnly,haveReal&&previousTime>0,hiddenDisplayed,t.QuadPart,hiddenDeadline);
            };
            auto newRealReady=[&]() {
                if(protectHiddenAnchor())return false;""")
    s=sub(s,"if(!credit && stagedSlot<0 && heldSlot<0 && jobState.load(std::memory_order_acquire)==0 && newRealReady())",
      "if(!jf::syntheticOnly && !credit && stagedSlot<0 && heldSlot<0 && jobState.load(std::memory_order_acquire)==0 && newRealReady())")
    # At the final arbitration do not claim a new anchor if one synthetic
    # result still needs to be delivered. This is bounded by a timeout.
    s=sub(s,"int slot=claimLatestMailbox(stagedSlot>=0?stagedSequence:lastSequence);",
      "int slot=protectHiddenAnchor()?-1:claimLatestMailbox(stagedSlot>=0?stagedSequence:lastSequence);")
    # Do not keep credit waiting behind stale present buffers when merely
    # ingesting a hidden anchor. The normal synthetic Present consumes it.
    s=sub(s,"                if(!credit) {\n                    HANDLE waits[]={d.presentWaitable,mailboxEvent,workerControlEvent_};",
      "                if(!credit && !(jf::syntheticOnly&&realReady)) {\n                    HANDLE waits[]={d.presentWaitable,mailboxEvent,workerControlEvent_};")
    s=sub(s,"                const bool real=slot>=0;\n                QueryPerformanceCounter(&now);",
      """                const bool real=slot>=0;
                if(!real&&!credit)continue;
                QueryPerformanceCounter(&now);""")
    # Real RAW remains pinned until the existing history consumer has
    # finished. Do not copy it to the visible backbuffer in hidden mode.
    s=sub(s,"                    d.queue->ExecuteCommandLists(1,direct);\n                    // V127:",
      "                    if(!jf::syntheticOnly)d.queue->ExecuteCommandLists(1,direct);\n                    // V127:")
    # Never run the compositor on a hidden RAW or reuse the prior anchor
    # with the new anchor's mouse calibration. LateWarp remains optional
    # on freshly generated images.
    s=sub(s,"const bool warpDue=v130WarpEnabled_ && haveReal",
      "const bool warpDue=!jf::syntheticOnly && v130WarpEnabled_ && haveReal")
    s=sub(s,"const bool asyncDue=v130WarpEnabled_&&haveReal",
      "const bool asyncDue=!jf::syntheticOnly&&v130WarpEnabled_&&haveReal")
    s=sub(s,"const auto warpDeadline=(!v130WarpEnabled_",
      "const auto warpDeadline=jf::syntheticOnly?std::numeric_limits<LONGLONG>::max():(!v130WarpEnabled_")
    s=sub(s,"                if(v130WarpEnabled_) {\n                    jfPoll();",
      "                if(v130WarpEnabled_ && jf::PresentRaw(jf::syntheticOnly,real)) {\n                    jfPoll();")
    s=sub(s,'                if(v132Native_)v124::Stage(L"NVIDIA Streamline Present");\n                HR(d.swapchain->Present(sync,flags),"V120 Present");credit=false;\n                if(v132Native_)v124::PresentEnd();',
      '''                if(jf::PresentRaw(jf::syntheticOnly,real)){
                    if(v132Native_)v124::Stage(L"NVIDIA Streamline Present");
                    HR(d.swapchain->Present(sync,flags),"V120 Present");credit=false;
                    if(v132Native_)v124::PresentEnd();
                    if(!real){
                        hiddenDisplayed=true;
                        if(!reuseWarp&&submittedFieldValid){
                            previousField=submittedField;previousFieldValid=true;
                            if(resyncCount<2)++resyncCount;
                        }
                        if(jf::syntheticOnly&&needFreshFrame_.exchange(false,std::memory_order_acq_rel)){
                            const auto epoch=focusEpoch_.load(std::memory_order_acquire);
                            if(!PostMessageW(outputWindow,WM_APP_OUTPUT_VISIBILITY,TRUE,static_cast<LPARAM>(epoch)))
                                needFreshFrame_.store(true,std::memory_order_release);
                        }
                    }
                }''')
    s=sub(s,"                    nextSynthetic=lastSubmit+step;",
      """                    if(jf::syntheticOnly){
                        hiddenDisplayed=false;hiddenDeadline=now.QuadPart+freq/20;
                        resyncField=previousField;resyncValid=previousFieldValid;resyncCount=0;
                        // Retain last output deadline; new anchors do not
                        // reset a 320Hz output clock to the capture cadence.
                        nextSynthetic=std::max(now.QuadPart,nextSynthetic);
                    }else nextSynthetic=lastSubmit+step;""")
    s=sub(s,"if(!d.allowTearing && d.phaseStable>=3 && d.phasePeriod>0 && d.phaseQpc>0 && lastSubmit>=d.phaseQpc &&",
      "if(!jf::syntheticOnly && !d.allowTearing && d.phaseStable>=3 && d.phasePeriod>0 && d.phaseQpc>0 && lastSubmit>=d.phaseQpc &&")
    s=sub(s,"                    if(needFreshFrame_.exchange(false,std::memory_order_acq_rel)) {",
      "                    if(!jf::syntheticOnly&&needFreshFrame_.exchange(false,std::memory_order_acq_rel)) {")
    s=sub(s,"if(v130WarpEnabled_)nextWarp=v133::NextWarp(submitTime,minStep);",
      "if(v130WarpEnabled_&&(!jf::syntheticOnly||!real))nextWarp=v133::NextWarp(submitTime,minStep);")
    s=sub(s,"specSequence=0;haveReal=false;latestTime=previousTime=lastSubmit=nextSynthetic=previousFlowDelta=0;nextWarp=0;",
      "specSequence=0;haveReal=false;latestTime=previousTime=lastSubmit=nextSynthetic=previousFlowDelta=0;nextWarp=0;hiddenDisplayed=false;hiddenDeadline=0;previousFieldValid=submittedFieldValid=resyncValid=false;resyncCount=2;")
    # Blend only the *regional correction field* over two actual output
    # frames. No temporal RGB feedback/ghost blend and no extra buffers.
    s=sub(s,"                    d.extrapolator.Draw(d.v129SpecList.Get()",
      """                    if(jf::syntheticOnly&&useRegional&&resyncValid)
                        for(unsigned i=0;i<24;++i)localField[i]=jf::SmoothResync(resyncField[i],localField[i],resyncCount);
                    d.extrapolator.Draw(d.v129SpecList.Get()""")
    s=sub(s,"                        if(useRegional)regionalMotion=nextRegional;",
      """                        if(useRegional)regionalMotion=nextRegional;
                        submittedField=localField;submittedFieldValid=useRegional;""")
    # The one-frame admission hold prevents unbounded starvation of OFA
    # when 1x1 is slower than capture. Allow the worker a little more time
    # to acquire its exact pair. No blocking new captures past the deadline.
    s=sub(s,"const LONGLONG jobDeadline=startWork.QuadPart+displayStep*2;",
      "const LONGLONG jobDeadline=startWork.QuadPart+(jf::syntheticOnly?std::max(displayStep*2,freq/40):displayStep*2);")
    return s
edit("main.cpp",main)
p=Path("fg/FrameWarp.ini")
s=p.read_text(encoding="utf-8")
s=re.sub(r'(?im)^(\s*(?:grid|nvof_grid)\s*=\s*)2\s*$',r'\g<1>1',s)
s+="\n[SyntheticOnly]\n; 1: never Present raw captures; reconstruct from hidden real anchors. 0: mixed mode.\n; Dynamic target pacing is used in synthetic-only mode.\nenabled=1\n"
p.write_text(s,encoding="utf-8")
p=Path("fg/tests/jf_continuous.cpp")
s=p.read_text(encoding="utf-8")
s=sub(s,"assert(ContinuousAlpha(500,10)==5);","assert(ContinuousAlpha(500,10)==1.25f);")
s=s.replace("m.Predict(500,5,","m.Predict(500,1.25f,").replace("m.Predict(600,5,","m.Predict(600,1.25f,")
p.write_text(s,encoding="utf-8")
Path("fg/tests/jf_synthetic_only.cpp").write_text(r'''#include "../source/jf_synthetic_only.h"
#include <cassert>
int main(){
 using namespace jf;
 assert(!PresentRaw(true,true));assert(PresentRaw(true,false));
 assert(PresentRaw(false,true));
 assert(HiddenAnchorProtected(true,true,false,10,50));
 assert(!HiddenAnchorProtected(true,true,true,10,50));
 assert(!HiddenAnchorProtected(true,true,false,50,50));
 assert(!HiddenAnchorProtected(true,false,false,10,50));
 assert(!HiddenAnchorProtected(false,true,false,10,50));
 assert(SmoothResync(10,0,0)==2);
 assert(SmoothResync(10,0,1)==1);
 assert(SmoothResync(10,0,2)==0);
}
''',encoding="utf-8")
print("Native 1x1 FAST, edge-aware vectors, hidden real anchors, bounded synthetic-only admission, regional-field resync.")
