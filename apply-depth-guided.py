from pathlib import Path
import shutil,sys
sys.stderr=sys.stdout
root=Path("fg")
p=root/"source/v117_extrapolation.h"
s=p.read_text(encoding="utf-8")
def sub(a,b):
    global s
    assert s.count(a)==1,(a,s.count(a))
    s=s.replace(a,b)
shutil.copyfile("fg_pair_depth.h",root/"source/fg_pair_depth.h")
sub('#include "blackwell_tile_head.h"','#include "blackwell_tile_head.h"\n#include "fg_pair_depth.h"')
sub('BlackwellTileHead neural_;','BlackwellTileHead neural_;\n    FgPairDepth depthWorker_;\n    ComPtr<ID3D12Resource> depthMap_;\n    int depthMode_{};')
sub('range.NumDescriptors=7;','range.NumDescriptors=8;')
sub('params[1].Constants.Num32BitValues=12;','params[1].Constants.Num32BitValues=13;')
sub('tileW_=(w+15)/16;tileH_=(h+15)/16;neural_.Init(dev,tileW_*tileH_);','''tileW_=(w+15)/16;tileH_=(h+15)/16;neural_.Init(dev,tileW_*tileH_);
        auto dd=td;dd.Width=336;dd.Height=252;dd.Format=DXGI_FORMAT_R32_FLOAT;
        HR(dev->CreateCommittedResource(&hp,D3D12_HEAP_FLAG_NONE,&dd,kFlowRead,nullptr,IID_PPV_ARGS(&depthMap_)),"AI metric depth texture");
        wchar_t exe[32768]{};const DWORD pathLen=GetModuleFileNameW(nullptr,exe,32768);
        if(!pathLen||pathLen>=32768)throw std::runtime_error("AI depth executable path unavailable");
        depthWorker_.Init(dev,w,h,depthMap_.Get(),std::filesystem::path(exe).parent_path());''')
sub('hd.NumDescriptors=4*DlssExperiment::kMaxInputSets*7;','hd.NumDescriptors=4*DlssExperiment::kMaxInputSets*8;')
sub('((pass*2+c)*DlssExperiment::kMaxInputSets+s)*7*stride_','((pass*2+c)*DlssExperiment::kMaxInputSets+s)*8*stride_')
sub('dev->CreateShaderResourceView(neural_.Output(),&ns,hnd);','''dev->CreateShaderResourceView(neural_.Output(),&ns,hnd);
            hnd.ptr+=stride_;sd.Format=DXGI_FORMAT_R32_FLOAT;
            dev->CreateShaderResourceView(depthMap_.Get(),&sd,hnd);''')
sub('ByteAddressBuffer learnedTile:register(t6);','ByteAddressBuffer learnedTile:register(t6);\nTexture2D<float> metricDepth:register(t7);')
sub('float cachePriorValid;};','float cachePriorValid;float depthMode;};')
sub('float2 flow(float2 uv){return backwardFlow.SampleLevel(samp,uv,0)*motionInv;}','''float2 rawFlow(float2 uv){return backwardFlow.SampleLevel(samp,uv,0)*motionInv;}
float depthAt(float2 uv,float2 v){
    // Previous-frame geometry is sampled by backward correspondence; current depth is direct.
    float2 q=uv+(depthMode>1.5?v:0);
    if(any(q<0)||any(q>1))return 0;
    uint w,h;metricDepth.GetDimensions(w,h);
    return metricDepth.Load(int3(min(uint2(saturate(q)*float2(w,h)),uint2(w-1,h-1)),0));
}
float2 flow(float2 uv){
    float2 raw=rawFlow(uv);
    float z=depthAt(uv,raw);
    if(z<=0)return raw;
    uint gw,gh;backwardFlow.GetDimensions(gw,gh);
    float2 g=uv*float2(gw,gh)-.5;
    int2 base=int2(floor(g));float2 f=frac(g);
    // Four original hardware flow vectors: no smoothing across a depth discontinuity.
    float2 sum=0;float weight=0;
    [unroll] for(int y=0;y<2;y++)[unroll] for(int x=0;x<2;x++){
        int2 p=clamp(base+int2(x,y),int2(0,0),int2(gw-1,gh-1));
        float2 m=backwardFlow.Load(int3(p,0))*motionInv;
        float2 center=(float2(p)+.5)/float2(gw,gh);
        float d=depthAt(center,m);
        float dz=abs(d-z)/max(.1,min(d,z));
        float k=(x?f.x:1-f.x)*(y?f.y:1-f.y);
        k*=d>0?1-smoothstep(.06,.22,dz):0;
        sum+=k*m;weight+=k;
    }
    // In ambiguous newly exposed regions retain the nearest original grid vector.
    if(weight<.04){
        int2 p=clamp(int2(floor(g+.5)),int2(0,0),int2(gw-1,gh-1));
        return backwardFlow.Load(int3(p,0))*motionInv;
    }
    return sum/weight;
}''')
# Both the background cache and final draw use the same stamped depth.
sub('((2+color)*DlssExperiment::kMaxInputSets+set)*7*stride_','((2+color)*DlssExperiment::kMaxInputSets+set)*8*stride_')
sub('(color*DlssExperiment::kMaxInputSets+set)*7*stride_','(color*DlssExperiment::kMaxInputSets+set)*8*stride_')
sub('valid?1.f:0.f};','valid?1.f:0.f,float(depthMode_)};')
sub('float(mh),0.0f};','float(mh),0.0f,float(depthMode_)};')
assert s.count('float args[12]')==2
s=s.replace('float args[12]','float args[13]')
assert s.count('Root32BitConstants(1,12,args,0)')==3
s=s.replace('Root32BitConstants(1,12,args,0)','Root32BitConstants(1,13,args,0)')
sub('    void CopyReal(ID3D12GraphicsCommandList* list,','''    void CaptureDepth(ID3D12CommandQueue* q,UINT color,LONGLONG stamp){
        depthWorker_.Capture(q,color_[color].Get(),stamp);
    }
    bool StageDepth(LONGLONG current,LONGLONG previous){
        depthMode_=depthWorker_.Stage(current,previous);return depthMode_!=0;
    }
    void RecordDepth(ID3D12GraphicsCommandList* list){
        depthWorker_.Record(list,depthMap_.Get());
    }
    void CopyReal(ID3D12GraphicsCommandList* list,''')
p.write_bytes(s.encode("utf-8"))
p=root/"source/main.cpp"
s=p.read_text(encoding="utf-8")
sub('d.frameFence->GetCompletedValue()>=lastGpuDone && !newRealReady()) {','d.frameFence->GetCompletedValue()>=lastGpuDone && !newRealReady() && d.extrapolator.StageDepth(latestTime,previousTime)) {')
sub('HR(d.v129SpecList->Reset(d.v129SpecAllocator.Get(),nullptr),"V129 speculative list reset");','HR(d.v129SpecList->Reset(d.v129SpecAllocator.Get(),nullptr),"V129 speculative list reset");\n                    d.extrapolator.RecordDepth(d.v129SpecList.Get());')
sub('c.lastReleaseDone[slot].store(release,std::memory_order_release);\n                }\n                QueryPerformanceCounter(&now);','c.lastReleaseDone[slot].store(release,std::memory_order_release);\n                    d.extrapolator.CaptureDepth(d.v120HistoryQueue.Get(),color,timestamp);\n                }\n                QueryPerformanceCounter(&now);')
p.write_bytes(s.encode("utf-8"))
p=root/"build-v64.cmd"
s=p.read_text(encoding="utf-8")
sub(' /I "."',' /I "." /I "..\\ai-runtime\\include"')
sub(' /link /SUBSYSTEM',' /link "..\\ai-runtime\\onnxruntime.lib" /SUBSYSTEM')
p.write_bytes(s.encode("utf-8"))
(root/"START-HERE.txt").write_text("FG Blackwell NvOFA + depth-guided motion experimental; offline only. NvFBC CUDA, native NvOFA 4x4 FAST, ExtraSS/GFFE/tile confidence and Reflex + Boost. Pretrained metric Depth Anything V2 Small with ORT DirectML on independent worker; CPU staging for depth only. Accept only matching current/previous real-frame depth, skip speculative frames when unavailable. No alternate capture or optical flow backend. No new camera calibration, VGGT or Reflex 2 integration in this revision. GPU model startup, quality and latency not yet verified.\n",encoding="utf-8")
print("Added metric depth worker and depth-aware hardware motion interpolation")
