#pragma once
#include <onnxruntime_cxx_api.h>
#include <dml_provider_factory.h>
#include <directml.h>
#include <d3dcompiler.h>
#include <atomic>
#include <thread>
#include <array>
#include <vector>
#include <memory>
#include <chrono>
#include <cmath>
#include <algorithm>
#include <filesystem>
#include <stdexcept>
#include <string>

// D3D12 device tensors. Separate normal-priority compute queue for inference;
// only GPU fence completion is observed by the presentation thread.
class UltraMetricDepth {
    template<class T> using Ptr=Microsoft::WRL::ComPtr<T>;
    Ptr<ID3D12Device> dev_;
    Ptr<ID3D12CommandQueue> inferQueue_;
    Ptr<IDMLDevice> dml_;
    Ptr<ID3D12Fence> inferFence_,jobFence_;
    Ptr<ID3D12Resource> input_;
    Ptr<ID3D12DescriptorHeap> heap_;
    Ptr<ID3D12RootSignature> prepRoot_,postRoot_;
    Ptr<ID3D12PipelineState> prepPSO_,postPSO_;
    std::unique_ptr<Ort::Env> env_;
    std::unique_ptr<Ort::Session> session_;
    const OrtDmlApi* api_{};
    void* inputAllocation_{};
    struct Bank {
        Ptr<ID3D12Resource> data;
        void* allocation{};
        UINT64 lastRead{};
        LONGLONG stamp{};
        float yaw{},pitch{};
        unsigned epoch{};
    };
    std::array<Bank,2> banks_;
    std::vector<int64_t> inputShape_,outputShape_;
    size_t inputBytes_{},outputBytes_{};
    UINT iw_{},ih_{},ow_{},oh_{},dw_{},dh_{},stride_{};
    std::string inputName_,outputName_;
    std::thread worker_;
    std::atomic<bool> stop_{false},busy_{false},failed_{false};
    std::atomic<int> published_{-1};
    std::atomic<unsigned> epoch_{0};
    UINT64 jobValue_{},inferValue_{};
    LONGLONG freq_{},jobTime_{},lastCapture_{};
    float jobYaw_{},jobPitch_{};
    unsigned jobEpoch_{};
    int jobBank_{};
    bool active_=false;
    HANDLE workEvent_{},stopEvent_{},captureEvent_{},inferEvent_{};
    std::atomic<LONGLONG> inferTicks_{0};
    float lastYaw_{},lastPitch_{};
    UINT64 lastPrepFence_=0;
    static LONGLONG Now(){LARGE_INTEGER q{};QueryPerformanceCounter(&q);return q.QuadPart;}
    static void Check(HRESULT h,const char* what){if(FAILED(h))throw std::runtime_error(std::string("GPU depth: ")+what);}
    static void Transition(ID3D12GraphicsCommandList* l,ID3D12Resource* r,D3D12_RESOURCE_STATES a,D3D12_RESOURCE_STATES b){
        if(a==b)return;
        D3D12_RESOURCE_BARRIER x{};x.Type=D3D12_RESOURCE_BARRIER_TYPE_TRANSITION;
        x.Transition={r,D3D12_RESOURCE_BARRIER_ALL_SUBRESOURCES,a,b};l->ResourceBarrier(1,&x);
    }
    static void Uav(ID3D12GraphicsCommandList* l,ID3D12Resource* r){
        D3D12_RESOURCE_BARRIER x{};x.Type=D3D12_RESOURCE_BARRIER_TYPE_UAV;x.UAV.pResource=r;l->ResourceBarrier(1,&x);
    }
    Ptr<ID3D12Resource> Buffer(size_t bytes){
        D3D12_HEAP_PROPERTIES hp{};hp.Type=D3D12_HEAP_TYPE_DEFAULT;hp.CreationNodeMask=hp.VisibleNodeMask=1;
        D3D12_RESOURCE_DESC rd{};rd.Dimension=D3D12_RESOURCE_DIMENSION_BUFFER;rd.Width=(bytes+255)&~size_t(255);rd.Height=1;rd.DepthOrArraySize=1;rd.MipLevels=1;rd.SampleDesc.Count=1;rd.Layout=D3D12_TEXTURE_LAYOUT_ROW_MAJOR;rd.Flags=D3D12_RESOURCE_FLAG_ALLOW_UNORDERED_ACCESS;
        Ptr<ID3D12Resource> r;Check(dev_->CreateCommittedResource(&hp,D3D12_HEAP_FLAG_NONE,&rd,D3D12_RESOURCE_STATE_UNORDERED_ACCESS,nullptr,IID_PPV_ARGS(&r)),"tensor buffer");return r;
    }
    D3D12_CPU_DESCRIPTOR_HANDLE Cpu(UINT n){auto h=heap_->GetCPUDescriptorHandleForHeapStart();h.ptr+=SIZE_T(n)*stride_;return h;}
    D3D12_GPU_DESCRIPTOR_HANDLE Gpu(UINT n){auto h=heap_->GetGPUDescriptorHandleForHeapStart();h.ptr+=UINT64(n)*stride_;return h;}
    void Pipeline(bool prep,const char* code,Ptr<ID3D12RootSignature>& root,Ptr<ID3D12PipelineState>& pso){
        D3D12_DESCRIPTOR_RANGE range{};range.RangeType=prep?D3D12_DESCRIPTOR_RANGE_TYPE_SRV:D3D12_DESCRIPTOR_RANGE_TYPE_UAV;
        range.NumDescriptors=1;range.BaseShaderRegister=0;range.OffsetInDescriptorsFromTableStart=0;
        D3D12_ROOT_PARAMETER p[3]{};
        p[0].ParameterType=D3D12_ROOT_PARAMETER_TYPE_32BIT_CONSTANTS;p[0].Constants.Num32BitValues=prep?4:12;p[0].Constants.ShaderRegister=0;
        p[1].ParameterType=D3D12_ROOT_PARAMETER_TYPE_DESCRIPTOR_TABLE;p[1].DescriptorTable={1,&range};
        p[2].ParameterType=prep?D3D12_ROOT_PARAMETER_TYPE_UAV:D3D12_ROOT_PARAMETER_TYPE_SRV;p[2].Descriptor.ShaderRegister=0;
        D3D12_ROOT_SIGNATURE_DESC desc{};desc.NumParameters=3;desc.pParameters=p;
        Ptr<ID3DBlob> sig,err,bytecode;
        Check(D3D12SerializeRootSignature(&desc,D3D_ROOT_SIGNATURE_VERSION_1,&sig,&err),"root signature");
        Check(dev_->CreateRootSignature(0,sig->GetBufferPointer(),sig->GetBufferSize(),IID_PPV_ARGS(&root)),"create root");
        Check(D3DCompile(code,strlen(code),nullptr,nullptr,nullptr,"CSMain","cs_5_0",D3DCOMPILE_OPTIMIZATION_LEVEL3,0,&bytecode,&err),"shader compile");
        D3D12_COMPUTE_PIPELINE_STATE_DESC pd{};pd.pRootSignature=root.Get();pd.CS={bytecode->GetBufferPointer(),bytecode->GetBufferSize()};
        Check(dev_->CreateComputePipelineState(&pd,IID_PPV_ARGS(&pso)),"compute PSO");
    }
    static constexpr char prepShader[]=R"HLSL(
Texture2D<float4> src:register(t0);
RWByteAddressBuffer tensor:register(u0);
cbuffer C:register(b0){uint sw,sh,iw,ih;};
[numthreads(8,8,1)]void CSMain(uint3 id:SV_DispatchThreadID){
 if(id.x>=iw||id.y>=ih)return;
 float2 q=clamp((float2(id.xy)+.5)*float2(sw,sh)/float2(iw,ih)-.5,0.,float2(sw-1,sh-1));
 int2 a=int2(floor(q)),b=min(a+1,int2(sw-1,sh-1));float2 f=frac(q);
 float3 c=lerp(lerp(src.Load(int3(a,0)).rgb,src.Load(int3(b.x,a.y,0)).rgb,f.x),
               lerp(src.Load(int3(a.x,b.y,0)).rgb,src.Load(int3(b,0)).rgb,f.x),f.y);
 c=(c-float3(.485,.456,.406))/float3(.229,.224,.225);
 uint n=id.y*iw+id.x,k=iw*ih;
 tensor.Store(4*n,asuint(c.x));tensor.Store(4*(n+k),asuint(c.y));tensor.Store(4*(n+2*k),asuint(c.z));
}
)HLSL";
    static constexpr char postShader[]=R"HLSL(
ByteAddressBuffer metric:register(t0);
RWTexture2D<float> depth:register(u0);
cbuffer C:register(b0){uint dw,dh,ow,oh;float tx,ty,oldYaw,oldPitch,newYaw,newPitch,maxJump,pad;};
float3 ToWorld(float3 r,float y,float p){
 float cy=cos(y),sy=sin(y),cp=cos(p),sp=sin(p);
 return float3(cy*r.x+sy*(sp*r.y+cp*r.z),cp*r.y-sp*r.z,-sy*r.x+cy*(sp*r.y+cp*r.z));
}
float3 ToView(float3 r,float y,float p){
 float cy=cos(y),sy=sin(y),cp=cos(p),sp=sin(p);
 return float3(cy*r.x-sy*r.z,sy*sp*r.x+cp*r.y+cy*sp*r.z,sy*cp*r.x-sp*r.y+cy*cp*r.z);
}
float Z(int2 q){q=clamp(q,0,int2(ow-1,oh-1));return asfloat(metric.Load(4*(q.y*ow+q.x)));}
[numthreads(8,8,1)]void CSMain(uint3 id:SV_DispatchThreadID){
 if(id.x>=dw||id.y>=dh)return;
 float2 uv=(float2(id.xy)+.5)/float2(dw,dh);
 float3 ray=float3((2*uv.x-1)*tx,(1-2*uv.y)*ty,1);
 float3 old=ToView(ToWorld(ray,newYaw,newPitch),oldYaw,oldPitch);
 if(old.z<=.01)return;
 float2 u=float2(.5+.5*old.x/(old.z*tx),.5-.5*old.y/(old.z*ty));
 if(any(u<=0)||any(u>=1))return;
 float2 pos=u*float2(ow,oh)-.5;int2 q=int2(round(pos));
 float m=Z(q);
 if(!isfinite(m)||m<=0)return;
 float4 adjacent=float4(Z(q+int2(1,0)),Z(q-int2(1,0)),Z(q+int2(0,1)),Z(q-int2(0,1)));
 // Avoid stale depth on uncertain depth discontinuities, and leave
 // flow-derived depth at disoccluded edges or invalid estimates.
 if(any(!isfinite(adjacent))||any(adjacent<=0)||any(abs(adjacent-m)>max(.2,m*maxJump)))return;
 m=clamp(m/old.z,.1,1000.);
 const float z=1000./999.9;
 depth[id.xy]=saturate(z-.1*z/m);
}
)HLSL";
    static size_t Count(const std::vector<int64_t>& shape){size_t n=1;for(auto d:shape){if(d<=0||d>4096||n>size_t(1<<25)/size_t(d))throw std::runtime_error("invalid depth tensor shape");n*=size_t(d);}return n;}
    void Infer(int bank){
        const auto start=Now();
        Ort::MemoryInfo mem("DML",OrtDeviceAllocator,0,OrtMemTypeDefault);
        auto in=Ort::Value::CreateTensor(mem,inputAllocation_,inputBytes_,inputShape_.data(),inputShape_.size(),ONNX_TENSOR_ELEMENT_DATA_TYPE_FLOAT);
        auto out=Ort::Value::CreateTensor(mem,banks_[bank].allocation,outputBytes_,outputShape_.data(),outputShape_.size(),ONNX_TENSOR_ELEMENT_DATA_TYPE_FLOAT);
        const char* names[]={inputName_.c_str()},*outs[]={outputName_.c_str()};
        session_->Run(Ort::RunOptions{nullptr},names,&in,1,outs,&out,1);
        Check(inferQueue_->Signal(inferFence_.Get(),++inferValue_),"inference fence");
        if(inferFence_->GetCompletedValue()<inferValue_){
            Check(inferFence_->SetEventOnCompletion(inferValue_,inferEvent_),"inference event");
            // Once submitted, drain the inference before releasing GPU allocations.
            const auto wait=WaitForSingleObject(inferEvent_,INFINITE);
            if(wait!=WAIT_OBJECT_0)throw std::runtime_error("inference wait failed");
        }
        if(inferFence_->GetCompletedValue()==UINT64_MAX)throw std::runtime_error("depth GPU removed");
        const auto elapsed=std::max<LONGLONG>(1,Now()-start);
        const auto prev=inferTicks_.load(std::memory_order_relaxed);
        inferTicks_.store(prev?prev+(elapsed-prev)/4:elapsed,std::memory_order_release);
    }
    void Work() noexcept{
        try{
            while(!stop_.load()){
                HANDLE work[]={stopEvent_,workEvent_};
                auto wake=WaitForMultipleObjects(2,work,FALSE,INFINITE);
                if(wake==WAIT_OBJECT_0)break;
                if(wake!=WAIT_OBJECT_0+1)throw std::runtime_error("depth worker wait failed");
                if(!busy_.load(std::memory_order_acquire))continue;
                if(jobFence_->GetCompletedValue()<jobValue_){
                    Check(jobFence_->SetEventOnCompletion(jobValue_,captureEvent_),"capture event");
                    HANDLE events[]={stopEvent_,captureEvent_};
                    wake=WaitForMultipleObjects(2,events,FALSE,INFINITE);
                    if(wake==WAIT_OBJECT_0)break;
                    if(wake!=WAIT_OBJECT_0+1)throw std::runtime_error("capture fence wait failed");
                }
                if(jobFence_->GetCompletedValue()==UINT64_MAX)throw std::runtime_error("capture GPU removed");
                if(stop_.load())break;
                const int b=jobBank_;Infer(b);
                auto& dst=banks_[b];dst.stamp=jobTime_;dst.yaw=jobYaw_;dst.pitch=jobPitch_;dst.epoch=jobEpoch_;
                published_.store(b,std::memory_order_release);
                jobFence_.Reset();busy_.store(false,std::memory_order_release);
            }
        }catch(...){failed_.store(true,std::memory_order_release);busy_.store(false,std::memory_order_release);}
    }
public:
    ~UltraMetricDepth(){
        Shutdown();
        session_.reset();
        if(api_){if(inputAllocation_)Ort::GetApi().ReleaseStatus(api_->FreeGPUAllocation(inputAllocation_));
            for(auto& b:banks_)if(b.allocation)Ort::GetApi().ReleaseStatus(api_->FreeGPUAllocation(b.allocation));}
    }
    void Init(ID3D12Device* d,UINT,UINT,ID3D12Resource* depth,const std::filesystem::path& dir,UINT){
        dev_=d;auto dd=depth->GetDesc();dw_=UINT(dd.Width);dh_=dd.Height;
        LARGE_INTEGER f{};QueryPerformanceFrequency(&f);freq_=f.QuadPart;
        D3D12_COMMAND_QUEUE_DESC q{};q.Type=D3D12_COMMAND_LIST_TYPE_COMPUTE;q.Priority=D3D12_COMMAND_QUEUE_PRIORITY_NORMAL;
        Check(d->CreateCommandQueue(&q,IID_PPV_ARGS(&inferQueue_)),"independent inference queue");
        Check(d->CreateFence(0,D3D12_FENCE_FLAG_NONE,IID_PPV_ARGS(&inferFence_)),"inference fence");
        HMODULE ml=LoadLibraryW(L"DirectML.dll");if(!ml)throw std::runtime_error("DirectML missing");
        using Create=HRESULT(WINAPI*)(ID3D12Device*,DML_CREATE_DEVICE_FLAGS,REFIID,void**);
        auto create=reinterpret_cast<Create>(GetProcAddress(ml,"DMLCreateDevice"));
        if(!create)throw std::runtime_error("DMLCreateDevice unavailable");
        Check(create(d,DML_CREATE_DEVICE_FLAG_NONE,IID_PPV_ARGS(&dml_)),"DirectML device");
        Ort::ThrowOnError(Ort::GetApi().GetExecutionProviderApi("DML",ORT_API_VERSION,reinterpret_cast<const void**>(&api_)));
        env_=std::make_unique<Ort::Env>(ORT_LOGGING_LEVEL_ERROR,"FG GPU depth");
        Ort::SessionOptions opt;opt.DisableMemPattern();opt.SetExecutionMode(ORT_SEQUENTIAL);opt.SetGraphOptimizationLevel(GraphOptimizationLevel::ORT_ENABLE_ALL);opt.SetIntraOpNumThreads(1);
        Ort::ThrowOnError(api_->SessionOptionsAppendExecutionProvider_DML1(opt,dml_.Get(),inferQueue_.Get()));
        const auto model=dir/L"ai-depth.onnx";session_=std::make_unique<Ort::Session>(*env_,model.c_str(),opt);
        if(session_->GetInputCount()!=1||session_->GetOutputCount()!=1)throw std::runtime_error("unsupported model");
        Ort::AllocatorWithDefaultOptions alloc;
        inputName_=session_->GetInputNameAllocated(0,alloc).get();outputName_=session_->GetOutputNameAllocated(0,alloc).get();
        auto ti=session_->GetInputTypeInfo(0);auto in=ti.GetTensorTypeAndShapeInfo();inputShape_=in.GetShape();
        if(inputShape_.size()!=4||inputShape_[0]!=1||inputShape_[1]!=3||in.GetElementType()!=ONNX_TENSOR_ELEMENT_DATA_TYPE_FLOAT)throw std::runtime_error("expected fixed NCHW FP32 model");
        iw_=UINT(inputShape_[3]);ih_=UINT(inputShape_[2]);inputBytes_=Count(inputShape_)*sizeof(float);
        // Startup only: discover actual output shape and warm up model.
        std::vector<float> zero(inputBytes_/sizeof(float));
        auto cpu=Ort::MemoryInfo::CreateCpu(OrtArenaAllocator,OrtMemTypeDefault);
        auto t=Ort::Value::CreateTensor<float>(cpu,zero.data(),zero.size(),inputShape_.data(),inputShape_.size());
        const char* names[]={inputName_.c_str()},*outs[]={outputName_.c_str()};
        auto warm=session_->Run(Ort::RunOptions{nullptr},names,&t,1,outs,1);
        auto info=warm[0].GetTensorTypeAndShapeInfo();outputShape_=info.GetShape();
        if(outputShape_.size()<2||info.GetElementType()!=ONNX_TENSOR_ELEMENT_DATA_TYPE_FLOAT)throw std::runtime_error("unexpected output");
        ow_=UINT(outputShape_.back());oh_=UINT(outputShape_[outputShape_.size()-2]);outputBytes_=Count(outputShape_)*sizeof(float);
        if(outputBytes_!=size_t(ow_)*oh_*sizeof(float))throw std::runtime_error("unexpected output extent");
        input_=Buffer(inputBytes_);Ort::ThrowOnError(api_->CreateGPUAllocationFromD3DResource(input_.Get(),&inputAllocation_));
        for(auto& b:banks_){b.data=Buffer(outputBytes_);Ort::ThrowOnError(api_->CreateGPUAllocationFromD3DResource(b.data.Get(),&b.allocation));}
        D3D12_DESCRIPTOR_HEAP_DESC hd{};hd.Type=D3D12_DESCRIPTOR_HEAP_TYPE_CBV_SRV_UAV;hd.NumDescriptors=2;hd.Flags=D3D12_DESCRIPTOR_HEAP_FLAG_SHADER_VISIBLE;
        Check(d->CreateDescriptorHeap(&hd,IID_PPV_ARGS(&heap_)),"depth descriptors");
        stride_=d->GetDescriptorHandleIncrementSize(hd.Type);
        D3D12_UNORDERED_ACCESS_VIEW_DESC uv{};uv.Format=DXGI_FORMAT_R32_FLOAT;uv.ViewDimension=D3D12_UAV_DIMENSION_TEXTURE2D;
        d->CreateUnorderedAccessView(depth,nullptr,&uv,Cpu(1));
        Pipeline(true,prepShader,prepRoot_,prepPSO_);Pipeline(false,postShader,postRoot_,postPSO_);
        workEvent_=CreateEventW(nullptr,FALSE,FALSE,nullptr);
        stopEvent_=CreateEventW(nullptr,TRUE,FALSE,nullptr);
        captureEvent_=CreateEventW(nullptr,FALSE,FALSE,nullptr);
        inferEvent_=CreateEventW(nullptr,FALSE,FALSE,nullptr);
        if(!workEvent_||!stopEvent_||!captureEvent_||!inferEvent_)throw std::runtime_error("depth event creation failed");
        worker_=std::thread([this]{Work();});active_=true;
    }
    bool Active()const{return active_&&!failed_.load();}
    void Reset(){epoch_.fetch_add(1);lastCapture_=0;lastYaw_=lastPitch_=0;}
    void Capture(ID3D12GraphicsCommandList* l,ID3D12Resource* back,ID3D12Fence* fence,UINT64 done,LONGLONG stamp,float yaw,float pitch,D3D12_RESOURCE_STATES state){
        if(!Active()||busy_.load(std::memory_order_acquire)||stamp<=0)return;
        // Motion-sensitive 24-60 Hz requested cadence, additionally bounded
        // by measured wall-time inference duty (~33%). No queued backlog.
        const double turn=std::abs(std::remainder(double(yaw-lastYaw_),6.283185307179586))+std::abs(pitch-lastPitch_);
        const int requested=turn>.035?60:(turn>.008?40:24);
        const auto measured=inferTicks_.load(std::memory_order_acquire);
        const auto spacing=std::max<LONGLONG>(freq_/requested,3*measured);
        if(lastCapture_&&stamp-lastCapture_<spacing)return;
        // A descriptor is only rewritten after the previous GPU use completes.
        if(lastPrepFence_&&fence->GetCompletedValue()<lastPrepFence_)return;
        int b=published_.load(std::memory_order_acquire)==0?1:0;
        if(fence->GetCompletedValue()<banks_[b].lastRead)return;
        const auto desc=back->GetDesc();
        if(desc.Format!=DXGI_FORMAT_B8G8R8A8_UNORM&&desc.Format!=DXGI_FORMAT_R8G8B8A8_UNORM)return;
        D3D12_SHADER_RESOURCE_VIEW_DESC sv{};sv.Format=desc.Format;sv.ViewDimension=D3D12_SRV_DIMENSION_TEXTURE2D;sv.Shader4ComponentMapping=D3D12_DEFAULT_SHADER_4_COMPONENT_MAPPING;sv.Texture2D.MipLevels=1;
        dev_->CreateShaderResourceView(back,&sv,Cpu(0));
        const auto ns=D3D12_RESOURCE_STATE_NON_PIXEL_SHADER_RESOURCE;
        Transition(l,back,state,ns);
        ID3D12DescriptorHeap* heaps[]={heap_.Get()};l->SetDescriptorHeaps(1,heaps);
        l->SetPipelineState(prepPSO_.Get());l->SetComputeRootSignature(prepRoot_.Get());
        const UINT c[]={UINT(desc.Width),desc.Height,iw_,ih_};
        l->SetComputeRoot32BitConstants(0,4,c,0);l->SetComputeRootDescriptorTable(1,Gpu(0));l->SetComputeRootUnorderedAccessView(2,input_->GetGPUVirtualAddress());
        l->Dispatch((iw_+7)/8,(ih_+7)/8,1);Uav(l,input_.Get());
        Transition(l,back,ns,state);
        jobFence_=fence;jobValue_=done;jobTime_=stamp;jobYaw_=yaw;jobPitch_=pitch;jobEpoch_=epoch_.load();jobBank_=b;lastCapture_=stamp;lastYaw_=yaw;lastPitch_=pitch;lastPrepFence_=done;
        busy_.store(true,std::memory_order_release);
        if(!SetEvent(workEvent_)){failed_.store(true);busy_.store(false,std::memory_order_release);}
    }
    bool Apply(ID3D12GraphicsCommandList* l,UINT,ID3D12Resource* depth,LONGLONG stamp,float yaw,float pitch,float tx,float ty,UINT64 done){
        if(!Active())return false;
        const int i=published_.load(std::memory_order_acquire);if(i<0)return false;
        auto& b=banks_[i];
        if(b.epoch!=epoch_.load()||stamp<b.stamp||stamp-b.stamp>freq_*50/1000)return false;
        const double angle=std::abs(std::remainder(double(yaw-b.yaw),6.283185307179586))+std::abs(pitch-b.pitch);
        if(angle>.06||tx<=0||ty<=0)return false;
        // The flow proxy has already been written. Replace only confident
        // valid depth pixels, retaining the proxy on disocclusions/edges.
        const auto ns=D3D12_RESOURCE_STATE_NON_PIXEL_SHADER_RESOURCE,ua=D3D12_RESOURCE_STATE_UNORDERED_ACCESS;
        Transition(l,b.data.Get(),ua,ns);Transition(l,depth,ns,ua);
        ID3D12DescriptorHeap* heaps[]={heap_.Get()};l->SetDescriptorHeaps(1,heaps);
        l->SetPipelineState(postPSO_.Get());l->SetComputeRootSignature(postRoot_.Get());
        struct C{UINT dw,dh,ow,oh;float tx,ty,oy,op,ny,np,jump,pad;} c{dw_,dh_,ow_,oh_,tx,ty,b.yaw,b.pitch,yaw,pitch,.25f,0.f};
        l->SetComputeRoot32BitConstants(0,12,&c,0);l->SetComputeRootDescriptorTable(1,Gpu(1));l->SetComputeRootShaderResourceView(2,b.data->GetGPUVirtualAddress());
        l->Dispatch((dw_+7)/8,(dh_+7)/8,1);
        Transition(l,depth,ua,ns);Transition(l,b.data.Get(),ns,ua);b.lastRead=done;
        return true;
    }
    void Shutdown(){
        active_=false;stop_.store(true);
        if(stopEvent_)SetEvent(stopEvent_);
        if(worker_.joinable())worker_.join();
        for(HANDLE* e:{&workEvent_,&stopEvent_,&captureEvent_,&inferEvent_})if(*e){CloseHandle(*e);*e=nullptr;}
    }
};
