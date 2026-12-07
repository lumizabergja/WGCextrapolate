from pathlib import Path
import re
root=Path("fg/source")
assets=Path("fg/justflow-original")
def sub(s,a,b):
    assert s.count(a)==1,"fused latency anchor mismatch: "+a[:160]
    return s.replace(a,b,1)
def edit(n,f):
    p=root/n;p.write_text(f(p.read_text(encoding="utf-8")),encoding="utf-8")

# Use the existing temporal protection functions unchanged. The motion
# expansion now produces the dense half-float field AND both protection
# maps in one dispatch. Match the half conversion before scoring motion,
# since the previous first-prediction pass sampled the stored RG16F field.
warp=(assets/"warp-native-center.hlsl").read_text(encoding="utf-8")
functions=warp[warp.index("float StaticWeight("):warp.index("[numthreads(8, 8, 1)]")]
fused=r'''
ByteAddressBuffer packedFlow:register(t0);
Texture2D<float> gcur:register(t1);
Texture2D<float> gprev:register(t2);
Texture2D<float> previousHud:register(t3);
RWTexture2D<float2> outputFlow:register(u0);
RWTexture2D<float> weightOut:register(u1);
RWTexture2D<float> hudOut:register(u2);
SamplerState samp:register(s0);
cbuffer Extent:register(b0){uint fw,fh,gw,gh,w,h,priorHudValid;};
float2 ReadFlow(int2 p){
 uint x=packedFlow.Load(4*(p.y*fw+p.x));
 return float2(int(x<<16)>>16,int(x)>>16);
}
'''+functions+r'''
[numthreads(16,8,1)]
void Convert(uint3 id:SV_DispatchThreadID){
 if(id.x>=w||id.y>=h)return;
 const int2 limit=int2(fw-1,fh-1);
 const float2 q=(float2(id.xy)+.5)*float2(gw,gh)/float2(w,h)/2-.5;
 const int2 a=int2(floor(q));const float2 t=frac(q);
 const int2 c00=clamp(a,0,limit),c10=clamp(a+int2(1,0),0,limit);
 const int2 c01=clamp(a+int2(0,1),0,limit),c11=clamp(a+int2(1,1),0,limit);
 float2 v=lerp(lerp(ReadFlow(c00),ReadFlow(c10),t.x),lerp(ReadFlow(c01),ReadFlow(c11),t.x),t.y);
 v=v/32.*float2(w,h)/float2(gw,gh);
 if(length(v)<.5)v=0;
 v=float2(f16tof32(f32tof16(v.x)),f16tof32(f32tof16(v.y)));
 outputFlow[id.xy]=v;
 const float2 uv=(float2(id.xy)+.5)/float2(w,h);
 const float confidence=HudConfidence(int2(id.xy));
 hudOut[id.xy]=confidence;
 weightOut[id.xy]=max(StaticWeight(uv,v/float2(w,h)),smoothstep(.65,.95,confidence));
}
'''
(assets/"expand-protect-fused.hlsl").write_text(fused,encoding="utf-8")

def extrap(s):
    # Same immutable table for both history-valid command-list variants.
    s=sub(s,"hd.NumDescriptors=NvofBridge::kFlowSlots*2*2;",
      "hd.NumDescriptors=NvofBridge::kFlowSlots*2*7;")
    s=sub(s,"cr[0].NumDescriptors=1;","cr[0].NumDescriptors=4;")
    s=sub(s,"cr[1].NumDescriptors=1;cr[1].OffsetInDescriptorsFromTableStart=1;",
      "cr[1].NumDescriptors=3;cr[1].OffsetInDescriptorsFromTableStart=4;")
    s=sub(s,"cp[1].Constants.Num32BitValues=6;","cp[1].Constants.Num32BitValues=7;")
    s=sub(s,"D3D12_ROOT_SIGNATURE_DESC cs{};cs.NumParameters=2;cs.pParameters=cp;",
      "D3D12_ROOT_SIGNATURE_DESC cs{};cs.NumParameters=2;cs.pParameters=cp;cs.NumStaticSamplers=1;cs.pStaticSamplers=&sampler;")
    a=s.index('R"CONVERT(')+len('R"CONVERT(');b=s.index(')CONVERT";',a)
    s=s[:a]+fused+s[b:]
    s=sub(s,"UINT slot,ID3D12Resource* motion) {",
      "UINT slot,ID3D12Resource* motion,bool priorHudValid=false) {")
    s=sub(s,"const UINT offset=(slot*2+index)*2;","const UINT offset=(slot*2+index)*7;")
    s=sub(s,"dev->CreateShaderResourceView(motion,&raw,cpu);cpu.ptr+=stride_;",
      """dev->CreateShaderResourceView(motion,&raw,cpu);cpu.ptr+=stride_;
        jf::Srv(dev,gray_[index].Get(),cpu);cpu.ptr+=stride_;
        jf::Srv(dev,gray_[1-index].Get(),cpu);cpu.ptr+=stride_;
        jf::Srv(dev,hud_[1-index].Get(),cpu);cpu.ptr+=stride_;""")
    s=sub(s,"dev->CreateUnorderedAccessView(dst,nullptr,&u,cpu);",
      """dev->CreateUnorderedAccessView(dst,nullptr,&u,cpu);cpu.ptr+=stride_;
        jf::Uav(dev,weight_[index].Get(),cpu);cpu.ptr+=stride_;
        jf::Uav(dev,hud_[index].Get(),cpu);
        jf::Barrier(list,weight_[index].Get(),jf::Read,D3D12_RESOURCE_STATE_UNORDERED_ACCESS);
        jf::Barrier(list,hud_[index].Get(),jf::Read,D3D12_RESOURCE_STATE_UNORDERED_ACCESS);""")
    s=sub(s,"const UINT extent[]={flowW_,flowH_,jf::GrayW(w_),jf::GrayH(h_),w_,h_};",
      "const UINT extent[]={flowW_,flowH_,jf::GrayW(w_),jf::GrayH(h_),w_,h_,priorHudValid?1u:0u};")
    s=sub(s,"list->SetComputeRoot32BitConstants(1,6,extent,0);",
      "list->SetComputeRoot32BitConstants(1,7,extent,0);")
    s=sub(s,"Transition(list,dst,D3D12_RESOURCE_STATE_UNORDERED_ACCESS,kFlowRead);",
      """Transition(list,dst,D3D12_RESOURCE_STATE_UNORDERED_ACCESS,kFlowRead);
        jf::Barrier(list,weight_[index].Get(),D3D12_RESOURCE_STATE_UNORDERED_ACCESS,jf::Read);
        jf::Barrier(list,hud_[index].Get(),D3D12_RESOURCE_STATE_UNORDERED_ACCESS,jf::Read);""")
    return s
edit("v117_extrapolation.h",extrap)

def main(s):
    s=sub(s,"v121CompactLists[NvofBridge::kFlowSlots][2];",
      "v121CompactLists[NvofBridge::kFlowSlots][2][2];")
    s=sub(s,"for(UINT flow=0;flow<NvofBridge::kFlowSlots;++flow)for(UINT col=0;col<2;++col) {",
      "for(UINT flow=0;flow<NvofBridge::kFlowSlots;++flow)for(UINT col=0;col<2;++col)for(UINT prior=0;prior<2;++prior) {")
    s=sub(s,"auto& l=d.v121CompactLists[flow][col];",
      "auto& l=d.v121CompactLists[flow][col][prior];")
    s=sub(s,"col,flow,gDLSS.CompactFlowResource(flow));","col,flow,gDLSS.CompactFlowResource(flow),prior!=0);")
    s=sub(s,"ID3D12CommandList* motion[]={d.v121CompactLists[flow][color].Get()};",
      """const bool priorHud=previousTime>0&&jfHudTime[1-color]==previousTime;
                        ID3D12CommandList* motion[]={d.v121CompactLists[flow][color][priorHud?1:0].Get()};""")
    s=sub(s,"motionReady[color]=++d.v120HistorySerial;",
      "motionReady[color]=++d.v120HistorySerial;jfWeightGeneration[color]=motionReady[color];jfHudTime[color]=latestTime;")
    s=sub(s,"                        jfWeightGeneration[color]=motionReady[color];jfHudTime[color]=latestTime;\n                        specDone=",
      "                        specDone=")
    # On native dimensions cached direct PS now handles the first prediction
    # too. On scaled dimensions cached compute+blit remains necessary.
    s=sub(s,"jfWeightGeneration[jfFlow]==motionReady[jfFlow] &&\n                        d.v129SpecFence->GetCompletedValue()>=specDone);",
      "jfWeightGeneration[jfFlow]==motionReady[jfFlow] &&\n                        d.v120HistoryFence->GetCompletedValue()>=motionReady[jfFlow]);")
    # Deduplicate already enqueued queue waits, not CPU-observed
    # completion: a queued wait also orders every subsequent submission
    # on that history queue. Never suppress a larger fence value.
    s=sub(s,"            auto protectHistory=[&](){",
      """            UINT64 historyWaitSpec=0,historyWaitFrame=0,historyWaitColor=0;
            auto historyWait=[&](ID3D12Fence* fence,UINT64 value,UINT64& enqueued,const char* reason){
                if(value>enqueued && fence->GetCompletedValue()<value){
                    HR(d.v120HistoryQueue->Wait(fence,value),reason);
                    enqueued=value;
                }
            };
            auto protectHistory=[&](){""")
    s=sub(s,'HR(d.v120HistoryQueue->Wait(d.v129SpecFence.Get(),specDone),"V129 speculative history reader");',
      'historyWait(d.v129SpecFence.Get(),specDone,historyWaitSpec,"V129 speculative history reader");')
    s=sub(s,'HR(d.v120HistoryQueue->Wait(d.frameFence.Get(),historyReadDone[color]),"V121 compact history reader");',
      'historyWait(d.frameFence.Get(),historyReadDone[color],historyWaitFrame,"V121 compact history reader");')
    s=sub(s,'HR(d.v120HistoryQueue->Wait(d.frameFence.Get(),historyReadDone[color]),"V120 previous history reader");',
      'historyWait(d.frameFence.Get(),historyReadDone[color],historyWaitFrame,"V120 previous history reader");')
    s=sub(s,'HR(d.v120HistoryQueue->Wait(d.colorReadyFence.Get(),ready),"V120 history capture ready");',
      'historyWait(d.colorReadyFence.Get(),ready,historyWaitColor,"V120 history capture ready");')
    return s
edit("main.cpp",main)

# Timing-based nonblocking admission for the existing Tensor pass. If the
# last timed kernel is not complete, publish raw flow for this pair; if
# expensive, pause refinement for seven pairs, then measure again. This
# is not a separate asynchronous AI stream and never advertises one.
def cuda(s):
    s=sub(s,"void* refineModule{}; void* refineFunction{};",
      """void* refineModule{}; void* refineFunction{};
    using CuElapsed=int(__stdcall*)(float*,void*,void*);
    CuElapsed elapsed{};void* refineStart{};void* refineEnd{};
    bool refinePending=false;unsigned refineCooldown=0;bool refineAlways=false;
    bool AdmitRefinement(){
        if(refineAlways||!refineStart||!refineEnd||!elapsed||!queryEvent)return true;
        if(refinePending){
            if(queryEvent(refineEnd)!=0)return false;
            float ms=0.f;
            if(elapsed(&ms,refineStart,refineEnd)==0&&ms>.60f)refineCooldown=7;
            refinePending=false;
        }
        if(refineCooldown){--refineCooldown;return false;}
        return true;
    }""")
    s=sub(s,'if(log_)log_(L"FP16 Tensor Core learned motion refinement enabled (synthetic-trained residual model).");',
      '''wchar_t always[8]{};
                c.refineAlways=GetEnvironmentVariableW(L"FG_TENSOR_ALWAYS",always,8)!=0;
                c.elapsed=Function<CudaApi::CuElapsed>(cudaLibrary_,"cuEventElapsedTime");
                if(c.elapsed&&c.queryEvent&&c.createEvent&&c.destroyEvent&&!c.refineAlways){
                    if(c.createEvent(&c.refineStart,0)!=0)c.refineStart=nullptr;
                    if(c.createEvent(&c.refineEnd,0)!=0)c.refineEnd=nullptr;
                }
                if(log_)log_(L"FP16 Tensor Core motion refinement; adaptive raw-flow admission above 0.60 ms unless FG_TENSOR_ALWAYS set.");''')
    s=sub(s,"} else if(c.refineFunction && grid_==2) {","} else if(c.refineFunction && grid_==2 && c.AdmitRefinement()) {")
    s=sub(s,"            if(c.launch(c.refineFunction,(w+63)/64,h,1,128,1,1,0,cudaOutputStream_,args,nullptr)!=0)break;",
      """            const bool timed=c.refineStart&&c.refineEnd&&!c.refineAlways&&
                c.recordEvent(c.refineStart,cudaOutputStream_)==0;
            if(c.launch(c.refineFunction,(w+63)/64,h,1,128,1,1,0,cudaOutputStream_,args,nullptr)!=0)break;
            if(timed&&c.recordEvent(c.refineEnd,cudaOutputStream_)==0)c.refinePending=true;""")
    s=sub(s,"            c.refineModule=c.refineFunction=nullptr;",
      """            c.refineModule=c.refineFunction=nullptr;
            if(c.refineStart&&c.destroyEvent)c.destroyEvent(c.refineStart);
            if(c.refineEnd&&c.destroyEvent)c.destroyEvent(c.refineEnd);
            c.refineStart=c.refineEnd=nullptr;c.refinePending=false;""")
    return s
edit("nvof_cuda_bridge.cpp",cuda)
print("Fused expansion+temporal protection, native first-prediction direct rendering, deduplicated ordered history waits, adaptive Tensor admission.")
