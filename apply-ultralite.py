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
