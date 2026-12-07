from pathlib import Path
root=Path("fg/source")
def sub(s,a,b):
    assert s.count(a)==1,"hybrid anchor mismatch: "+a[:160]
    return s.replace(a,b,1)
def edit(n,f):
    p=root/n;p.write_text(f(p.read_text(encoding="utf-8")),encoding="utf-8")

# Optional Intel compute worker. Only copies the existing completed motion
# statistics (4.5 KiB per real pair), never a color frame. The rendering
# thread never waits for the auxiliary GPU or its mailbox mutex.
(root/"jf_intel_predict.h").write_text(r'''#pragma once
#include <d3d11.h>
#include <dxgi1_2.h>
#include <d3dcompiler.h>
#include <wrl/client.h>
#include <array>
#include <algorithm>
#include <cmath>
#include <atomic>
#include <mutex>
#include <condition_variable>
#include <thread>
#include <cstring>
namespace jf {
class IntelPredict {
    using Clock=long long;
    struct Job { Clock a{},b{}; std::array<float,1152> v{}; };
    struct Result { Clock a{},b{}; float scale=1.f; };
    std::mutex mutex_;
    std::condition_variable cv_;
    Job pending_{};
    Result result_{};
    bool dirty_=false,stop_=false;
    std::atomic<bool> ready_{false};
    std::thread worker_;
    static constexpr char shader_[]=R"HLSL(
StructuredBuffer<float4> vectors:register(t0);
RWStructuredBuffer<float> ratios:register(u0);
[numthreads(64,1,1)]
void CSMain(uint3 id:SV_DispatchThreadID){
 if(id.x>=576)return;
 float4 v=vectors[id.x];float a=length(v.xy),b=length(v.zw);
 float similarity=dot(v.xy,v.zw)/max(a*b,1e-6);
 ratios[id.x]=(a>.5 && b>.5 && similarity>.94 && b/a>.65 && b/a<1.55)?b/a:-1;
}
)HLSL";
    void Run() noexcept {
        using Microsoft::WRL::ComPtr;
        ComPtr<IDXGIFactory1> factory;
        if(FAILED(CreateDXGIFactory1(IID_PPV_ARGS(&factory))))return;
        ComPtr<IDXGIAdapter1> intel;
        for(UINT i=0;;++i){
            ComPtr<IDXGIAdapter1> a;
            if(FAILED(factory->EnumAdapters1(i,&a)))break;
            DXGI_ADAPTER_DESC1 d{};
            if(SUCCEEDED(a->GetDesc1(&d)) && d.VendorId==0x8086 && !(d.Flags&DXGI_ADAPTER_FLAG_SOFTWARE)){
                intel=a;break;
            }
        }
        if(!intel)return;
        ComPtr<ID3D11Device> dev;ComPtr<ID3D11DeviceContext> ctx;
        D3D_FEATURE_LEVEL level=D3D_FEATURE_LEVEL_11_0,actual{};
        if(FAILED(D3D11CreateDevice(intel.Get(),D3D_DRIVER_TYPE_UNKNOWN,nullptr,0,&level,1,D3D11_SDK_VERSION,&dev,&actual,&ctx)))return;
        ComPtr<ID3DBlob> code,errors;
        if(FAILED(D3DCompile(shader_,sizeof(shader_)-1,nullptr,nullptr,nullptr,"CSMain","cs_5_0",D3DCOMPILE_OPTIMIZATION_LEVEL3,0,&code,&errors)))return;
        ComPtr<ID3D11ComputeShader> cs;
        if(FAILED(dev->CreateComputeShader(code->GetBufferPointer(),code->GetBufferSize(),nullptr,&cs)))return;
        D3D11_BUFFER_DESC desc{};
        desc.ByteWidth=576*16;desc.Usage=D3D11_USAGE_DEFAULT;
        desc.BindFlags=D3D11_BIND_SHADER_RESOURCE;desc.MiscFlags=D3D11_RESOURCE_MISC_BUFFER_STRUCTURED;desc.StructureByteStride=16;
        ComPtr<ID3D11Buffer> input,output,staging;
        if(FAILED(dev->CreateBuffer(&desc,nullptr,&input)))return;
        desc.ByteWidth=576*4;desc.BindFlags=D3D11_BIND_UNORDERED_ACCESS;desc.StructureByteStride=4;
        if(FAILED(dev->CreateBuffer(&desc,nullptr,&output)))return;
        desc.Usage=D3D11_USAGE_STAGING;desc.BindFlags=0;desc.CPUAccessFlags=D3D11_CPU_ACCESS_READ;desc.MiscFlags=0;desc.StructureByteStride=0;
        if(FAILED(dev->CreateBuffer(&desc,nullptr,&staging)))return;
        D3D11_SHADER_RESOURCE_VIEW_DESC sd{};sd.Format=DXGI_FORMAT_UNKNOWN;sd.ViewDimension=D3D11_SRV_DIMENSION_BUFFER;sd.Buffer.NumElements=576;
        ComPtr<ID3D11ShaderResourceView> srv;
        if(FAILED(dev->CreateShaderResourceView(input.Get(),&sd,&srv)))return;
        D3D11_UNORDERED_ACCESS_VIEW_DESC ud{};ud.Format=DXGI_FORMAT_UNKNOWN;ud.ViewDimension=D3D11_UAV_DIMENSION_BUFFER;ud.Buffer.NumElements=576;
        ComPtr<ID3D11UnorderedAccessView> uav;
        if(FAILED(dev->CreateUnorderedAccessView(output.Get(),&ud,&uav)))return;
        ready_.store(true,std::memory_order_release);
        Job previous{};
        for(;;){
            Job j;
            {
                std::unique_lock<std::mutex> l(mutex_);
                cv_.wait(l,[&]{return stop_||dirty_;});
                if(stop_)break;
                j=pending_;dirty_=false;
            }
            float scale=1.f;
            if(previous.b==j.a && previous.b>previous.a && j.b>j.a){
                const float dt=float(j.b-j.a)/float(previous.b-previous.a);
                if(dt>.5f&&dt<2.f){
                    std::array<float,2304> p{};
                    for(unsigned i=0;i<576;++i){
                        p[i*4]=previous.v[i*2]*dt;p[i*4+1]=previous.v[i*2+1]*dt;
                        p[i*4+2]=j.v[i*2];p[i*4+3]=j.v[i*2+1];
                    }
                    ctx->UpdateSubresource(input.Get(),0,nullptr,p.data(),0,0);
                    ID3D11ShaderResourceView* sr[]={srv.Get()};
                    ID3D11UnorderedAccessView* ua[]={uav.Get()};
                    ctx->CSSetShader(cs.Get(),nullptr,0);ctx->CSSetShaderResources(0,1,sr);ctx->CSSetUnorderedAccessViews(0,1,ua,nullptr);
                    ctx->Dispatch(9,1,1);
                    sr[0]=nullptr;ua[0]=nullptr;
                    ctx->CSSetShaderResources(0,1,sr);ctx->CSSetUnorderedAccessViews(0,1,ua,nullptr);
                    ctx->CopyResource(staging.Get(),output.Get());
                    D3D11_MAPPED_SUBRESOURCE mapped{};
                    // This wait is exclusively on the independent worker.
                    if(SUCCEEDED(ctx->Map(staging.Get(),0,D3D11_MAP_READ,0,&mapped))){
                        const float* v=static_cast<const float*>(mapped.pData);
                        std::array<float,576> good{};unsigned n=0;
                        for(unsigned i=0;i<576;++i)if(std::isfinite(v[i])&&v[i]>0)good[n++]=v[i];
                        ctx->Unmap(staging.Get(),0);
                        if(n>=192){
                            auto mid=good.begin()+n/2;
                            std::nth_element(good.begin(),mid,good.begin()+n);
                            const float median=*mid;
                            unsigned coherent=0;
                            for(unsigned i=0;i<n;++i)if(std::abs(good[i]-median)<.12f)++coherent;
                            if(coherent>=n*3/4)scale=std::clamp(1.f+.25f*(median-1.f),.9f,1.1f);
                        }
                    }
                }
            }
            previous=j;
            {std::lock_guard<std::mutex> l(mutex_);result_={j.a,j.b,scale};}
        }
        ready_.store(false,std::memory_order_release);
    }
public:
    explicit IntelPredict(bool enable){
        wchar_t disabled[8]{};
        if(enable && !GetEnvironmentVariableW(L"FG_DISABLE_INTEL_PREDICT",disabled,8)){
            try{worker_=std::thread([this]{Run();});}catch(...){}
        }
    }
    ~IntelPredict(){
        {std::lock_guard<std::mutex> l(mutex_);stop_=true;}
        cv_.notify_one();if(worker_.joinable())worker_.join();
    }
    void Submit(Clock a,Clock b,const float* v){
        if(!ready_.load(std::memory_order_acquire))return;
        std::unique_lock<std::mutex> l(mutex_,std::try_to_lock);
        if(!l.owns_lock()||b<=a)return;
        pending_.a=a;pending_.b=b;std::memcpy(pending_.v.data(),v,sizeof(float)*1152);dirty_=true;
        l.unlock();cv_.notify_one();
    }
    float Scale(Clock a,Clock b){
        if(!ready_.load(std::memory_order_acquire))return 1.f;
        std::unique_lock<std::mutex> l(mutex_,std::try_to_lock);
        return l.owns_lock()&&result_.a==a&&result_.b==b?result_.scale:1.f;
    }
};
}
''',encoding="utf-8")

# Reuse the exact existing completed readback, no new readback command.
def main(s):
    s='#include "jf_intel_predict.h"\n'+s
    s=sub(s,"            UINT64 jfWeightGeneration[2]{};",
      """            jf::IntelPredict intelPredict(v130WarpEnabled_);
            UINT64 intelGeneration[2]{};
            float intelScale[2]{1.f,1.f};
            UINT64 jfWeightGeneration[2]{};""")
    s=sub(s,"                    jfValid[i]=jfT0[i]>0 && jfT1[i]>jfT0[i] && d.extrapolator.Median(i,jfMedianX[i],jfMedianY[i]);",
      """                    float vectors[1152];
                    jfValid[i]=jfT0[i]>0 && jfT1[i]>jfT0[i] && d.extrapolator.Median(i,jfMedianX[i],jfMedianY[i],vectors);
                    if(jfValid[i])intelPredict.Submit(jfT0[i],jfT1[i],vectors);""")
    s=sub(s,"                            alpha=std::min(fraction,float(v133::SafeMotionWindow(delta,freq))/float(delta));",
      """                            // Freeze the auxiliary result for the entire pair,
                            // with the original safe horizon and no render wait.
                            if(intelGeneration[color]!=motionReady[color]){
                                intelGeneration[color]=motionReady[color];
                                intelScale[color]=intelPredict.Scale(previousTime,latestTime);
                            }
                            alpha=std::min(fraction*intelScale[color],float(v133::SafeMotionWindow(delta,freq))/float(delta));""")
    return s
edit("main.cpp",main)

# Direct pixel pass on the already cached path: same source coordinates,
# flow sample, original protection weight, rects and native core.
# Keep original compute+blit for first prediction and scaled outputs.
p=Path("fg/justflow-original/warp-native-center.hlsl")
ps=p.read_text(encoding="utf-8")
ps=sub(ps,"RWTexture2D<float4> dst   : register(u0);","")
ps=sub(ps,"RWTexture2D<float> weightOut : register(u1);","")
ps=sub(ps,"[numthreads(8, 8, 1)]\nvoid CSMain(uint3 id : SV_DispatchThreadID)\n{\n    if (id.x >= w || id.y >= h) return;",
  "float4 PSDirect(float4 position:SV_Position):SV_Target\n{\n    const uint3 id=uint3(uint2(position.xy),0);")
ps=sub(ps,"        dst[id.xy] = float4(src[id.xy].rgb, 1);\n        return;","        return float4(src[id.xy].rgb,1);")
ps=sub(ps,"""    float ws;
    [branch] if(reuseWeights!=0) ws=cachedWeight.Load(int3(id.xy,0));
    else {
        ws=StaticWeight(uv,duv);
        weightOut[id.xy]=ws;
    }""","    const float ws=cachedWeight.Load(int3(id.xy,0));")
ps=sub(ps,"    dst[id.xy] = float4(c.rgb, 1);","    return float4(c.rgb,1);")
Path("fg/justflow-original/warp-direct-cached.hlsl").write_text(ps,encoding="utf-8")

def extrap(s):
    s=sub(s,"bool Median(UINT i,float& x,float& y){","bool Median(UINT i,float& x,float& y,float* vectors=nullptr){")
    s=sub(s,"float xs[576],ys[576];for(UINT j=0;j<576;++j){",
      "if(vectors)memcpy(vectors,p,1152*sizeof(float));\n        float xs[576],ys[576];for(UINT j=0;j<576;++j){")
    s=sub(s,"ComPtr<ID3D12PipelineState> pso_,warpCompute_;","ComPtr<ID3D12PipelineState> pso_,warpCompute_,directPSO_;")
    s=sub(s,"ComPtr<ID3D12RootSignature> warpRoot_;","ComPtr<ID3D12RootSignature> warpRoot_,directRoot_;")
    s=sub(s,"        range.NumDescriptors=2;",
      """        params[0].DescriptorTable={1,&range};
        rs.Flags=D3D12_ROOT_SIGNATURE_FLAG_ALLOW_INPUT_ASSEMBLER_INPUT_LAYOUT;
        blob.Reset();rsError.Reset();
        HR(D3D12SerializeRootSignature(&rs,D3D_ROOT_SIGNATURE_VERSION_1,&blob,&rsError),"JustFlow direct cached root serialize");
        HR(dev->CreateRootSignature(0,blob->GetBufferPointer(),blob->GetBufferSize(),IID_PPV_ARGS(&directRoot_)),"JustFlow direct cached root");
        range.NumDescriptors=2;""")
    s=sub(s,'        HR(dev->CreateGraphicsPipelineState(&p,IID_PPV_ARGS(&pso_)),"V117 full extrapolation PSO");',
      '''        HR(dev->CreateGraphicsPipelineState(&p,IID_PPV_ARGS(&pso_)),"V117 full extrapolation PSO");
        static constexpr char directShader[]=R"JFDIRECT('''+ps+''')JFDIRECT";
        ComPtr<ID3DBlob> directCode,directError;
        const HRESULT directHr=D3DCompile(directShader,sizeof(directShader)-1,nullptr,nullptr,nullptr,"PSDirect","ps_5_0",D3DCOMPILE_OPTIMIZATION_LEVEL3,0,&directCode,&directError);
        if(FAILED(directHr))throw std::runtime_error("JustFlow direct cached shader compile failed");
        p.pRootSignature=directRoot_.Get();p.PS={directCode->GetBufferPointer(),directCode->GetBufferSize()};
        HR(dev->CreateGraphicsPipelineState(&p,IID_PPV_ARGS(&directPSO_)),"JustFlow direct cached PSO");''')
    s=sub(s,"        if(!reuseWeights)jf::Barrier(list,weight_[color].Get(),jf::Read,D3D12_RESOURCE_STATE_UNORDERED_ACCESS);",
      """        if(reuseWeights && outW==w_ && outH==h_){
            Transition(list,back,D3D12_RESOURCE_STATE_PRESENT,D3D12_RESOURCE_STATE_RENDER_TARGET);
            list->SetPipelineState(directPSO_.Get());list->SetGraphicsRootSignature(directRoot_.Get());
            ID3D12DescriptorHeap* dh[]={heap_.Get()};list->SetDescriptorHeaps(1,dh);
            auto direct=heap_->GetGPUDescriptorHandleForHeapStart();
            direct.ptr+=((color*DlssExperiment::kMaxInputSets+set)*2+1)*8*stride_;
            list->SetGraphicsRootDescriptorTable(0,direct);list->SetGraphicsRoot32BitConstants(1,13,&args,0);
            D3D12_VIEWPORT vp{0,0,float(outW),float(outH),0,1};D3D12_RECT sc{0,0,LONG(outW),LONG(outH)};
            list->RSSetViewports(1,&vp);list->RSSetScissorRects(1,&sc);list->OMSetRenderTargets(1,&rtv,FALSE,nullptr);
            list->IASetPrimitiveTopology(D3D_PRIMITIVE_TOPOLOGY_TRIANGLELIST);list->DrawInstanced(3,1,0,0);
            Transition(list,back,D3D12_RESOURCE_STATE_RENDER_TARGET,D3D12_RESOURCE_STATE_PRESENT);
            return;
        }
        if(!reuseWeights)jf::Barrier(list,weight_[color].Get(),jf::Read,D3D12_RESOURCE_STATE_UNORDERED_ACCESS);""")
    return s
edit("v117_extrapolation.h",extrap)
print("Intel auxiliary motion-grid predictor and native cached direct render path added.")
