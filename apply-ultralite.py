from pathlib import Path
import re
root=Path("fg/source")
def sub(s,a,b):
    if s.count(a)!=1: raise RuntimeError("UltraLite anchor mismatch: "+a[:100])
    return s.replace(a,b,1)
def edit(name,fn):
    p=root/name
    p.write_text(fn(p.read_text(encoding="utf-8")),encoding="utf-8")
def main(s):
    s=sub(s,"gDLSS.InitializeFlatDepth(d.preprocessQueue.Get());","if(!d.v117Extrapolate)gDLSS.InitializeFlatDepth(d.preprocessQueue.Get());")
    s=sub(s,"for(UINT i=0;i<kAllocatorCount;++i)if(timingDone[i] && timingDone[i]<=completed)","for(UINT i=0;i<1;++i)if(timingDone[i] && timingDone[i]<=completed)")
    s=sub(s,"UINT generatedLimit=multiplier_?multiplier_-1:5;","UINT generatedLimit=multiplier_?multiplier_-1:0;")
    s=sub(s,"generatedLimit=UINT(std::clamp<LONGLONG>((realInterval+minStep/2)/minStep-1,0,5))","generatedLimit=UINT(v133::DynamicGeneratedLimit(realInterval,minStep,freq))")
    s=sub(s,"const auto warpDeadline=nextWarp;","""const auto warpDeadline=nextWarp;
                if(!realReady && haveReal && synthetic<generatedLimit && now.QuadPart-nextSynthetic>=step) {
                    const auto missed=std::min<LONGLONG>((now.QuadPart-nextSynthetic)/step,generatedLimit-synthetic);
                    synthetic+=UINT(missed);nextSynthetic+=missed*step;specSequence=0;
                }""")
    s=sub(s,"std::min({elapsed,LONGLONG(generatedLimit)*step,freq/40})","std::min({elapsed,LONGLONG(generatedLimit)*step,delta})")
    s=sub(s,"if(gpuFrequency)d.v129SpecList->EndQuery(d.v121Timestamps.Get(),D3D12_QUERY_TYPE_TIMESTAMP,0);","""const bool sampleGpu=gpuFrequency && !timingDone[0] && ((lastSequence+synthetic)&7u)==0;
                    if(sampleGpu)d.v129SpecList->EndQuery(d.v121Timestamps.Get(),D3D12_QUERY_TYPE_TIMESTAMP,0);""")
    s=sub(s,"priorScale,gpuCost>displayStep/3);","priorScale,true);")
    s=sub(s,"if(gpuFrequency){\n                        d.v129SpecList->EndQuery","if(sampleGpu){\n                        d.v129SpecList->EndQuery")
    s=sub(s,"if(gpuFrequency)timingDone[0]=specDone;","if(sampleGpu)timingDone[0]=specDone;")
    return s
edit("main.cpp",main)
edit("v133_pacing.h",lambda s:sub(s,"using Tick=std::int64_t;","""using Tick=std::int64_t;
inline Tick DynamicGeneratedLimit(Tick realPeriod,Tick outputPeriod,Tick frequency) {
    if(realPeriod<=0 || outputPeriod<=0 || frequency<=0)return 0;
    const Tick window=std::min(realPeriod,(frequency+29)/30);
    return (window-1)/outputPeriod;
}"""))
shader="""// UltraLite: dedicated fixed-cost path.
Texture2D<float4> currentFrame:register(t0);
Texture2D<float2> backwardFlow:register(t1);
Texture2D<float4> previousFrame:register(t2);
SamplerState samp:register(s0);
cbuffer Settings:register(b0){float horizon;float2 motionInv;float maxMotion;float top;float bottom;float centerRadius;float aspect;float priorScale;float2 gridExtent;float fastMode;};
struct V{float4 p:SV_Position;float2 uv:TEXCOORD0;nointerpolation float scene:TEXCOORD1;};
float2 flow(float2 uv){return backwardFlow.SampleLevel(samp,uv,0)*motionInv;}
float cutSample(float2 uv){float2 q=uv+flow(uv);if(any(q<0)||any(q>1))return 0;return dot(abs(currentFrame.SampleLevel(samp,uv,0).rgb-previousFrame.SampleLevel(samp,q,0).rgb),float3(.333333,.333333,.333333));}
V VS(uint id:SV_VertexID){
    V o;float2 p=float2(id==2?3.0:-1.0,id==1?3.0:-1.0);
    o.p=float4(p,0,1);o.uv=float2((p.x+1)*0.5,1-(p.y+1)*0.5);
    o.scene=0;
    if(horizon>0.00001){float e=cutSample(float2(.2,.3))+cutSample(float2(.8,.3))+cutSample(float2(.5,.5))+cutSample(float2(.2,.7))+cutSample(float2(.8,.7));o.scene=smoothstep(.19,.32,e*.2);}
    return o;
}
float4 PS(V i):SV_Target {
    float2 uv=i.uv;float4 base=currentFrame.SampleLevel(samp,uv,0);
    float2 center=(uv-.5)*float2(aspect,1);
    [branch] if(horizon<=0.00001 || i.scene>0.9 || uv.y<=top || uv.y>=1-bottom || dot(center,center)<=centerRadius*centerRadius)return base;
    float2 v=flow(uv),q=uv+horizon*v;
    [branch] if(any(q<0)||any(q>1))return base;
    float2 mv=flow(q),old=q+mv;
    [branch] if(any(old<0)||any(old>1)||dot(mv,mv)>maxMotion*maxMotion)return base;
    float4 next=currentFrame.SampleLevel(samp,q,0);
    float3 prev=previousFrame.SampleLevel(samp,old,0).rgb;
    float residual=dot(abs(next.rgb-prev),float3(.333333,.333333,.333333));
    float2 diff=mv-v;
    float confidence=(1-smoothstep(.045,.20,residual))*(1-smoothstep(.003,.025,sqrt(dot(diff,diff))));
    return lerp(base,next,saturate(confidence));
}
"""
def hlsl(s):
    m=re.search(r'(static constexpr char shader\[\]=R"HLSL\()(.*?)(\)HLSL";)',s,re.S)
    if not m: raise RuntimeError("Shader anchor missing")
    return s[:m.start(2)]+"\n"+shader+s[m.end(2):]
edit("v117_extrapolation.h",hlsl)
def bridge(s):
    s=sub(s,'    if(fg) {\n        Check(supported(sl::kFeatureDLSS_G,ai)', '''    if(!fg && reflexTiming!=0) {
        Check(supported(sl::kFeatureReflex,ai),"Presenter Reflex support");
        Feature(reflexOptions,sl::kFeatureReflex,"slReflexSetOptions");
        sl::ReflexOptions ro{};
        ro.mode=boost ? sl::ReflexMode::eLowLatencyWithBoost : sl::ReflexMode::eLowLatency;
        Check(reflexOptions(ro),"Configure standalone presenter Reflex");
    }
    if(fg) {
        Check(supported(sl::kFeatureDLSS_G,ai)''')
    block='''    auto read=D3D12_RESOURCE_STATE_NON_PIXEL_SHADER_RESOURCE;
    for(UINT i=0;i<inputSetCount;++i) {
        Texture(inputSets[i].motion,rw,rh,DXGI_FORMAT_R16G16_FLOAT,read);
        Texture(inputSets[i].depth,rw,rh,DXGI_FORMAT_R32_FLOAT,D3D12_RESOURCE_STATE_UNORDERED_ACCESS);
        if(warpInputsRequired) Texture(inputSets[i].warpConfidence,rw,rh,DXGI_FORMAT_R16_FLOAT,read);
    }
'''
    s=sub(s,block,"")
    s=sub(s,"    cudaMotionTagged=false;\n    constexpr UINT descriptorBlock",'''    cudaMotionTagged=false;
    if(multiplier!=1 && !fg && !warpInputsRequired) {
        log(L"UltraLite: legacy motion/depth sets and resolve PSOs omitted.");
        return;
    }
'''+block+"    constexpr UINT descriptorBlock")
    return sub(s,"void DlssExperiment::Release() {\n    if(device) {","""void DlssExperiment::Release() {
    if(device) {
        if(!fg && reflexOptions && reflexTiming!=0) {sl::ReflexOptions o{};o.mode=sl::ReflexMode::eOff;reflexOptions(o);}""")
edit("dlss_bridge.cpp",bridge)
print("UltraLite source patch applied; all anchors matched")

from pathlib import Path
p=Path("fg/source/main.cpp")
s=p.read_text()
def change(a,b):
 global s
 assert s.count(a)==1,a
 s=s.replace(a,b)
change('    HANDLE v122ProgressEvent{},','    HANDLE predictionEvents[3]{}; // history, speculative render, final copy\n    HANDLE v122ProgressEvent{},')
change('    if(d.v122ProgressEvent){CloseHandle', '    for(auto& event:d.predictionEvents)if(event){CloseHandle(event);event=nullptr;}\n    if(d.v122ProgressEvent){CloseHandle')
change('            auto nearReal=[&](LONGLONG now) {\n                if(!haveCadence||!haveReal)return false;', '''            UINT64 armedPredictionValues[3]{};
            for(auto& event:d.predictionEvents) {
                event=CreateEventW(nullptr,FALSE,FALSE,nullptr);
                if(!event)throw std::runtime_error("Prediction fence event creation failed");
            }
            // The mailbox and deadline remain live even when a GPU queue stalls.
            auto waitPrediction=[&](LONGLONG deadline,int queue=-1,ID3D12Fence* fence=nullptr,UINT64 value=0) {
                if(newRealReady())return;
                HANDLE waits[]={mailboxEvent,workerControlEvent_,d.v117Timer,nullptr};
                DWORD count=3;
                if(fence) {
                    if(fence->GetCompletedValue()>=value)return;
                    waits[count++]=d.predictionEvents[queue];
                    // One registration per queue. An earlier outstanding value also wakes us.
                    if(!armedPredictionValues[queue]) {
                        HR(fence->SetEventOnCompletion(value,waits[3]),"Prediction dependency");
                        armedPredictionValues[queue]=value;
                    }
                }
                LARGE_INTEGER now{},delay{};
                QueryPerformanceCounter(&now);
                if(deadline<=now.QuadPart)return;
                delay.QuadPart=-std::max<LONGLONG>(1,(deadline-now.QuadPart)*10000000/freq);
                if(!SetWaitableTimer(d.v117Timer,&delay,0,nullptr,nullptr,FALSE))
                    throw std::runtime_error("Prediction deadline timer failed");
                const DWORD result=WaitForMultipleObjects(count,waits,FALSE,INFINITE);
                CancelWaitableTimer(d.v117Timer);
                if(result==WAIT_OBJECT_0+3)armedPredictionValues[queue]=0;
                if(result==WAIT_FAILED)throw std::runtime_error("Prediction dependency wait failed");
            };
            auto realGuardEnd=[&](LONGLONG now)->LONGLONG {
                if(!haveCadence||!haveReal)return 0;''')
change('return now>=expected-guard && now<expected+guard;', 'return now>=expected-guard && now<expected+guard ? expected+guard : 0;')
s=s.replace('nearReal(', 'realGuardEnd(')
anchor='                if(!realReady && !due && !warpDue) {'
change(anchor,'''                if(!realReady && prepare && !warpDue && flowResolved) {
                    LONGLONG deadline=due?nextSynthetic+step:nextSynthetic;
                    if(v130WarpEnabled_ && d.v130Warp.HasCache())deadline=std::min(deadline,warpDeadline);
                    if(const auto end=realGuardEnd(now.QuadPart)) {
                        waitPrediction(std::min(end,deadline));continue;
                    }
                    const bool matching=specSequence==lastSequence && specOrdinal==synthetic && specDone;
                    const auto historyValue=std::max({motionReady[color],historyReady[color],previousTime>0?historyReady[1-color]:0ull});
                    const auto graphicsValue=std::max(lastGpuDone,specCopyDone);
                    if(!matching && d.v120HistoryFence->GetCompletedValue()<historyValue) {
                        waitPrediction(deadline,0,d.v120HistoryFence.Get(),historyValue);continue;
                    }
                    if(d.v129SpecFence->GetCompletedValue()<specDone) {
                        waitPrediction(deadline,1,d.v129SpecFence.Get(),specDone);continue;
                    }
                    if(!matching && d.frameFence->GetCompletedValue()<graphicsValue) {
                        waitPrediction(deadline,2,d.frameFence.Get(),graphicsValue);continue;
                    }
                    // The blocking fence may have completed since the launch check.
                    if(!matching)continue;
                }
'''+anchor)
a=s.index('                    if(realGuardEnd(now.QuadPart)) {waitProgress');b=s.index('\n                }',a)
s=s[:a]+'                    continue; // Re-evaluate launch and exact dependency on the next pass.'+s[b:]
change('if(!real && !asyncDue && realGuardEnd(now.QuadPart)) {waitProgress(nullptr,nullptr,0,1);continue;}','''if(!real && !asyncDue) {
                    if(now.QuadPart>=nextSynthetic+step)continue;
                    if(const auto end=realGuardEnd(now.QuadPart)) {
                        auto wake=std::min(end,nextSynthetic+step);
                        if(v130WarpEnabled_ && d.v130Warp.HasCache())wake=std::min(wake,warpDeadline);
                        waitPrediction(wake);continue;
                    }
                }''')
change('if(!v130WarpEnabled_) {if(realGuardEnd(finalNow.QuadPart))continue;}','''// Keep unused presentation credit for a newer real frame or prediction.
                    if(!reuseWarp && finalNow.QuadPart>=nextSynthetic+step)continue;
                    if(!v130WarpEnabled_ && realGuardEnd(finalNow.QuadPart))continue;''')
p.write_text(s)

from pathlib import Path
import re
def edit(name,fn):
 p=Path('fg/source')/name
 s=p.read_text()
 t=fn(s)
 assert t!=s
 p.write_text(t)
def main(s):
 def sub(a,b):
  nonlocal s
  assert s.count(a)==1,a
  s=s.replace(a,b)
 sub('IDC_DYNAMIC_TARGET=108','IDC_DYNAMIC_TARGET=108, IDC_REFLEX2=109')
 sub('    static constexpr bool v130WarpEnabled_=false;\n    static constexpr bool v132Native_=false;', '    bool v132Native_{};')
 s=s.replace('v130WarpEnabled_', 'v132Native_')
 sub('warp!=0 || grid!=4','warp>1 || grid!=4')
 sub('        engineMode_=true;', '        engineMode_=true;\n        v132Native_=warp==1;')
 sub('    CreateWindowW(L"BUTTON",L"Start",','''    CreateWindowW(L"BUTTON",L"Reflex 2 Frame Warp",WS_CHILD|WS_VISIBLE|WS_TABSTOP|BS_AUTOCHECKBOX,
        365,115,195,32,control_,reinterpret_cast<HMENU>(IDC_REFLEX2),instance_,nullptr);
    CreateWindowW(L"BUTTON",L"Start",''')
 sub('    auto engineExe=std::filesystem::path(exe);','''    const bool reflex2=IsDlgButtonChecked(control_,IDC_REFLEX2)==BST_CHECKED;
    auto engineExe=std::filesystem::path(exe);
    if(reflex2)engineExe=engineExe.parent_path()/L"Latewarp27"/L"FG.exe";''')
 sub('L" 0 4 "+engineStopEventName_', '(reflex2?L" 1 4 ":L" 0 4 ")+engineStopEventName_')
 s=re.sub(r'(?m)^( +)EnableWindow\(GetDlgItem\(control_, IDC_MULTIPLIER\), (TRUE|FALSE)\);',r'\g<0>\n\1EnableWindow(GetDlgItem(control_, IDC_REFLEX2), \2);',s)
 sub('d.v117Extrapolate=multiplier_!=1;', 'd.v117Extrapolate=multiplier_!=1 || v132Native_;')
 sub('gDLSS.Load(false);','gDLSS.Load(v132Native_);')
 sub('gCompactMotionInputs && FastFgPath() && multiplier_!=1);','gCompactMotionInputs && FastFgPath() && d.v117Extrapolate);')
 sub('if(gV102DirectOfa && !frameWarpEnabled_ && multiplier_!=1)', 'if(gV102DirectOfa && !frameWarpEnabled_ && d.v117Extrapolate)')
 sub('d.swapchain.Reset();d.streamlinePresentQueue.Reset();}', 'd.swapchain.Reset();d.streamlinePresentQueue.Reset();d.factory.Reset();}')
 # Remove the nested constant-true native checks inside the enabled branch.
 return s
edit('main.cpp',main)
def bridge(s):
 s=s.replace('if(nativeLatewarp) throw std::runtime_error("FG does not support Frame Warp.");','''if(nativeLatewarp) {
        v132Runtime_=true;
        v124::Load(factory,createDevice);
        return;
    }''')
 s=s.replace('if(!fg && reflexTiming!=0)', 'if(!v132Runtime_ && !fg && reflexTiming!=0)')
 s=s.replace('if(multiplier!=1 && !fg && !warpInputsRequired)', 'if((multiplier!=1 || v132Runtime_) && !fg && !warpInputsRequired)')
 return s
edit('dlss_bridge.cpp',bridge)
