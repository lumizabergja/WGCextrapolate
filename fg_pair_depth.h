#pragma once
#include <onnxruntime_cxx_api.h>
#include <dxgi1_4.h>
#include <atomic>
#include <thread>
#include <mutex>
#include <vector>
#include <memory>
#include <chrono>
#include <cmath>
#include <algorithm>
#include <cstring>
#include <array>
#include <filesystem>
#include <stdexcept>
#include <string>
extern "C" OrtStatus* ORT_API_CALL OrtSessionOptionsAppendExecutionProvider_DML(OrtSessionOptions*,int);

// Experimental metric depth: one outstanding real capture, independent GPU inference.
// The present thread never waits on inference or a worker mutex.
class FgPairDepth {
    template<class T> using Ptr=Microsoft::WRL::ComPtr<T>;
    Ptr<ID3D12Resource> readback_;
    Ptr<ID3D12Resource> upload_;
    Ptr<ID3D12CommandAllocator> copyAlloc_;
    Ptr<ID3D12GraphicsCommandList> copyList_;
    Ptr<ID3D12Fence> copyFence_;
    UINT64 copySerial_{};
    D3D12_PLACED_SUBRESOURCE_FOOTPRINT colorFoot_{},depthFoot_{};
    UINT64 colorBytes_{},depthBytes_{};
    UINT w_{},h_{},dw_{},dh_{},iw_{},ih_{};
    bool bgra_{},deviceDepth_{};
    std::unique_ptr<Ort::Env> env_;
    std::unique_ptr<Ort::Session> session_;
    std::string inputName_,outputName_;
    std::thread worker_;
    std::atomic<bool> stop_{false},busy_{false},failed_{false};
    Ptr<ID3D12Fence> jobFence_;
    UINT64 jobValue_{};
    LONGLONG jobTime_{},freq_{};
    struct Result { LONGLONG time{}; std::vector<float> depth; };
    Result result_;
    std::mutex resultMutex_;
    static void Check(HRESULT hr,const char* msg) {
        if(FAILED(hr))throw std::runtime_error(std::string("AI depth: ")+msg);
    }
    static void Transition(ID3D12GraphicsCommandList* l,ID3D12Resource* r,D3D12_RESOURCE_STATES before,D3D12_RESOURCE_STATES after){
        D3D12_RESOURCE_BARRIER b{};b.Type=D3D12_RESOURCE_BARRIER_TYPE_TRANSITION;
        b.Transition={r,D3D12_RESOURCE_BARRIER_ALL_SUBRESOURCES,before,after};l->ResourceBarrier(1,&b);
    }
    static Ptr<ID3D12Resource> Buffer(ID3D12Device* d,UINT64 size,D3D12_HEAP_TYPE type,D3D12_RESOURCE_STATES state){
        D3D12_HEAP_PROPERTIES hp{};hp.Type=type;hp.CreationNodeMask=hp.VisibleNodeMask=1;
        D3D12_RESOURCE_DESC rd{};rd.Dimension=D3D12_RESOURCE_DIMENSION_BUFFER;rd.Width=size;rd.Height=1;rd.DepthOrArraySize=1;rd.MipLevels=1;rd.SampleDesc.Count=1;rd.Layout=D3D12_TEXTURE_LAYOUT_ROW_MAJOR;
        Ptr<ID3D12Resource> r;Check(d->CreateCommittedResource(&hp,D3D12_HEAP_FLAG_NONE,&rd,state,nullptr,IID_PPV_ARGS(&r)),"staging buffer");return r;
    }
    static int AdapterIndex(ID3D12Device* d){
        Ptr<IDXGIFactory1> f;Check(CreateDXGIFactory1(IID_PPV_ARGS(&f)),"DXGI factory");
        const auto luid=d->GetAdapterLuid();
        for(UINT i=0;;++i){Ptr<IDXGIAdapter1> a;if(f->EnumAdapters1(i,&a)==DXGI_ERROR_NOT_FOUND)break;if(!a)break;
            DXGI_ADAPTER_DESC1 desc{};Check(a->GetDesc1(&desc),"adapter description");
            if(desc.AdapterLuid.LowPart==luid.LowPart&&desc.AdapterLuid.HighPart==luid.HighPart)return int(i);
        }throw std::runtime_error("AI depth: presenter GPU adapter not found");
    }
    void Infer(){
        const size_t pixels=size_t(iw_)*ih_;std::vector<float> input(3*pixels);
        void* mapped=nullptr;D3D12_RANGE read{0,SIZE_T(colorBytes_)};
        Check(readback_->Map(0,&read,&mapped),"map real capture");
        const auto* data=static_cast<const unsigned char*>(mapped)+colorFoot_.Offset;
        const float means[]={.485f,.456f,.406f},stds[]={.229f,.224f,.225f};
        for(UINT y=0;y<ih_;++y)for(UINT x=0;x<iw_;++x){
            const float sx=std::clamp((x+.5f)*w_/iw_-.5f,0.f,float(w_-1));
            const float sy=std::clamp((y+.5f)*h_/ih_-.5f,0.f,float(h_-1));
            const UINT x0=UINT(sx),y0=UINT(sy),x1=std::min(x0+1,w_-1),y1=std::min(y0+1,h_-1);
            const float ax=sx-x0,ay=sy-y0;
            for(UINT c=0;c<3;++c){const UINT k=bgra_?2-c:c;
                auto p=[&](UINT xx,UINT yy){return float(data[size_t(yy)*colorFoot_.Footprint.RowPitch+4*xx+k]);};
                const float a=p(x0,y0)*(1-ax)+p(x1,y0)*ax,b=p(x0,y1)*(1-ax)+p(x1,y1)*ax;
                input[size_t(c)*pixels+size_t(y)*iw_+x]=((a*(1-ay)+b*ay)/255.f-means[c])/stds[c];
            }
        }
        D3D12_RANGE none{0,0};readback_->Unmap(0,&none);
        const std::array<int64_t,4> shape{1,3,int64_t(ih_),int64_t(iw_)};
        auto mem=Ort::MemoryInfo::CreateCpu(OrtArenaAllocator,OrtMemTypeDefault);
        auto tensor=Ort::Value::CreateTensor<float>(mem,input.data(),input.size(),shape.data(),shape.size());
        const char* names[]={inputName_.c_str()},*outs[]={outputName_.c_str()};
        auto values=session_->Run(Ort::RunOptions{nullptr},names,&tensor,1,outs,1);
        auto info=values.at(0).GetTensorTypeAndShapeInfo();auto dims=info.GetShape();
        if(dims.size()<2||info.GetElementType()!=ONNX_TENSOR_ELEMENT_DATA_TYPE_FLOAT)throw std::runtime_error("AI depth: invalid model output");
        auto oh=dims[dims.size()-2],ow=dims.back();
        if(oh<=0||ow<=0||uint64_t(oh)*uint64_t(ow)!=info.GetElementCount())throw std::runtime_error("AI depth: unexpected output dimensions");
        const auto* z=values[0].GetTensorData<float>();
        // Keep positive metric estimates, not nonlinear D3D depth.
        // Nearest sampling deliberately avoids averaging incompatible depths at silhouettes.
        Result next;next.time=jobTime_;next.depth.resize(size_t(dw_)*dh_);
        for(UINT y=0;y<dh_;++y)for(UINT x=0;x<dw_;++x){
            const auto xx=std::min<int64_t>(ow-1,int64_t((x+.5)*ow/dw_));
            const auto yy=std::min<int64_t>(oh-1,int64_t((y+.5)*oh/dh_));
            float m=z[yy*ow+xx];
            if(!std::isfinite(m)||m<=0)throw std::runtime_error("AI depth: invalid metric estimate");
            m=std::clamp(m,.1f,1000.f);
            next.depth[size_t(y)*dw_+x]=deviceDepth_?std::clamp(1000.f/999.9f-(100.f/999.9f)/m,0.f,1.f):m;
        }
        {std::lock_guard<std::mutex> lock(resultMutex_);result_=std::move(next);}
    }
    void Work() noexcept {
        try{
            while(!stop_.load()){
                if(!busy_.load(std::memory_order_acquire)){std::this_thread::sleep_for(std::chrono::milliseconds(1));continue;}
                // Fence wait is on this worker only. Never block the presenter.
                while(!stop_.load()&&jobFence_->GetCompletedValue()<jobValue_)std::this_thread::sleep_for(std::chrono::milliseconds(1));
                if(stop_.load())break;
                Infer();jobFence_.Reset();busy_.store(false,std::memory_order_release);
            }
        }catch(...){failed_.store(true,std::memory_order_release);busy_.store(false,std::memory_order_release);}
    }
public:
    ~FgPairDepth(){Shutdown();}
    void Init(ID3D12Device* d,UINT w,UINT h,ID3D12Resource* depth,const std::filesystem::path& dir,bool deviceDepth=false){
        deviceDepth_=deviceDepth;w_=w;h_=h;auto dd=depth->GetDesc();dw_=UINT(dd.Width);dh_=dd.Height;
        // Choose modest patch-aligned resolution; the dynamic model accepts multiples of 14.
        iw_=336;ih_=std::clamp<UINT>(UINT(std::lround(double(iw_)*h_/w_/14))*14,112,336);
        LARGE_INTEGER f{};QueryPerformanceFrequency(&f);freq_=f.QuadPart;
        d->GetCopyableFootprints(&dd,0,1,0,&depthFoot_,nullptr,nullptr,&depthBytes_);
        upload_=Buffer(d,depthBytes_,D3D12_HEAP_TYPE_UPLOAD,D3D12_RESOURCE_STATE_GENERIC_READ);
        Check(d->CreateCommandAllocator(D3D12_COMMAND_LIST_TYPE_DIRECT,IID_PPV_ARGS(&copyAlloc_)),"depth copy allocator");
        Check(d->CreateCommandList(0,D3D12_COMMAND_LIST_TYPE_DIRECT,copyAlloc_.Get(),nullptr,IID_PPV_ARGS(&copyList_)),"depth copy list");
        Check(copyList_->Close(),"initial copy list close");
        Check(d->CreateFence(0,D3D12_FENCE_FLAG_NONE,IID_PPV_ARGS(&copyFence_)),"depth copy fence");
        auto model=dir/L"ai-depth.onnx";
        if(!std::filesystem::is_regular_file(model))throw std::runtime_error("AI depth: ai-depth.onnx missing");
        env_=std::make_unique<Ort::Env>(ORT_LOGGING_LEVEL_ERROR,"FG metric depth");
        Ort::SessionOptions options;options.DisableMemPattern();options.SetExecutionMode(ORT_SEQUENTIAL);
        options.SetGraphOptimizationLevel(GraphOptimizationLevel::ORT_ENABLE_ALL);
        options.SetIntraOpNumThreads(1);
        Ort::ThrowOnError(OrtSessionOptionsAppendExecutionProvider_DML(options,AdapterIndex(d)));
        session_=std::make_unique<Ort::Session>(*env_,model.c_str(),options);
        if(session_->GetInputCount()!=1||session_->GetOutputCount()!=1)throw std::runtime_error("AI depth: unsupported model signature");
        Ort::AllocatorWithDefaultOptions allocator;
        inputName_=session_->GetInputNameAllocated(0,allocator).get();outputName_=session_->GetOutputNameAllocated(0,allocator).get();
        auto ti=session_->GetInputTypeInfo(0);auto in=ti.GetTensorTypeAndShapeInfo();auto dims=in.GetShape();
        if(dims.size()!=4||in.GetElementType()!=ONNX_TENSOR_ELEMENT_DATA_TYPE_FLOAT||(dims[0]>0&&dims[0]!=1)||(dims[1]>0&&dims[1]!=3))throw std::runtime_error("AI depth: expected RGB NCHW float32");
        if(dims[2]>0)ih_=UINT(dims[2]);if(dims[3]>0)iw_=UINT(dims[3]);
        if(!iw_||!ih_||iw_>1024||ih_>1024)throw std::runtime_error("AI depth: input extent out of range");
        // Warm up and validate shape before the first present.
        std::vector<float> zero(size_t(iw_)*ih_*3);
        std::array<int64_t,4> shape{1,3,int64_t(ih_),int64_t(iw_)};
        auto mem=Ort::MemoryInfo::CreateCpu(OrtArenaAllocator,OrtMemTypeDefault);
        auto tensor=Ort::Value::CreateTensor<float>(mem,zero.data(),zero.size(),shape.data(),shape.size());
        const char* names[]={inputName_.c_str()},*outs[]={outputName_.c_str()};
        auto warm=session_->Run(Ort::RunOptions{nullptr},names,&tensor,1,outs,1);
        worker_=std::thread([this]{Work();});
    }
    // Queue the depth copy after the pristine color-history copy, on the history
    // queue only. One in-flight job; never wait on the presentation thread.
    bool Capture(ID3D12CommandQueue* q,ID3D12Resource* back,LONGLONG stamp,D3D12_RESOURCE_STATES sourceState=static_cast<D3D12_RESOURCE_STATES>(static_cast<UINT>(D3D12_RESOURCE_STATE_PIXEL_SHADER_RESOURCE)|static_cast<UINT>(D3D12_RESOURCE_STATE_NON_PIXEL_SHADER_RESOURCE))){
        if(failed_.load())throw std::runtime_error("AI depth inference failed; no alternate generation backend");
        if(busy_.load(std::memory_order_acquire)||copyFence_->GetCompletedValue()<copySerial_)return false;
        if(!readback_){
            Ptr<ID3D12Device> d;Check(back->GetDevice(IID_PPV_ARGS(&d)),"capture device");
            auto desc=back->GetDesc();bgra_=desc.Format==DXGI_FORMAT_B8G8R8A8_UNORM;
            if(!bgra_&&desc.Format!=DXGI_FORMAT_R8G8B8A8_UNORM)throw std::runtime_error("AI depth: unsupported capture format");
            d->GetCopyableFootprints(&desc,0,1,0,&colorFoot_,nullptr,nullptr,&colorBytes_);
            readback_=Buffer(d.Get(),colorBytes_,D3D12_HEAP_TYPE_READBACK,D3D12_RESOURCE_STATE_COPY_DEST);
        }
        Check(copyAlloc_->Reset(),"depth copy allocator reset");
        Check(copyList_->Reset(copyAlloc_.Get(),nullptr),"depth copy list reset");
        auto* l=copyList_.Get();
        constexpr auto readState=static_cast<D3D12_RESOURCE_STATES>(static_cast<UINT>(D3D12_RESOURCE_STATE_PIXEL_SHADER_RESOURCE)|static_cast<UINT>(D3D12_RESOURCE_STATE_NON_PIXEL_SHADER_RESOURCE));
        Transition(l,back,sourceState,D3D12_RESOURCE_STATE_COPY_SOURCE);
        D3D12_TEXTURE_COPY_LOCATION src{};src.pResource=back;src.Type=D3D12_TEXTURE_COPY_TYPE_SUBRESOURCE_INDEX;
        D3D12_TEXTURE_COPY_LOCATION dst{};dst.pResource=readback_.Get();dst.Type=D3D12_TEXTURE_COPY_TYPE_PLACED_FOOTPRINT;dst.PlacedFootprint=colorFoot_;
        l->CopyTextureRegion(&dst,0,0,0,&src,nullptr);
        Transition(l,back,D3D12_RESOURCE_STATE_COPY_SOURCE,sourceState);
        Check(l->Close(),"depth copy close");ID3D12CommandList* lists[]={l};q->ExecuteCommandLists(1,lists);
        Check(q->Signal(copyFence_.Get(),++copySerial_),"depth copy signal");
        jobFence_=copyFence_;jobValue_=copySerial_;jobTime_=stamp;busy_.store(true,std::memory_order_release);return true;
    }
    // The caller has already observed the previous speculative GPU fence.
    // Accept only current or immediately previous real frame, never a generated frame.
    int Stage(LONGLONG current,LONGLONG previous){
        if(failed_.load())throw std::runtime_error("AI depth inference failed; no alternate generation backend");
        std::unique_lock<std::mutex> lock(resultMutex_,std::try_to_lock);
        if(!lock||result_.depth.empty())return 0;
        int mode=result_.time==current?1:(previous>0&&result_.time==previous?2:0);
        if(!mode)return 0;
        void* data=nullptr;D3D12_RANGE none{0,0};
        Check(upload_->Map(0,&none,&data),"depth upload map");
        for(UINT y=0;y<dh_;++y)std::memcpy(static_cast<unsigned char*>(data)+depthFoot_.Offset+size_t(y)*depthFoot_.Footprint.RowPitch,result_.depth.data()+size_t(y)*dw_,size_t(dw_)*sizeof(float));
        upload_->Unmap(0,nullptr);return mode;
    }
    void Record(ID3D12GraphicsCommandList* l,ID3D12Resource* depth){
        constexpr auto readState=static_cast<D3D12_RESOURCE_STATES>(static_cast<UINT>(D3D12_RESOURCE_STATE_PIXEL_SHADER_RESOURCE)|static_cast<UINT>(D3D12_RESOURCE_STATE_NON_PIXEL_SHADER_RESOURCE));
        Transition(l,depth,readState,D3D12_RESOURCE_STATE_COPY_DEST);
        D3D12_TEXTURE_COPY_LOCATION src{};src.pResource=upload_.Get();src.Type=D3D12_TEXTURE_COPY_TYPE_PLACED_FOOTPRINT;src.PlacedFootprint=depthFoot_;
        D3D12_TEXTURE_COPY_LOCATION dst{};dst.pResource=depth;dst.Type=D3D12_TEXTURE_COPY_TYPE_SUBRESOURCE_INDEX;
        l->CopyTextureRegion(&dst,0,0,0,&src,nullptr);
        Transition(l,depth,D3D12_RESOURCE_STATE_COPY_DEST,readState);
    }
    void Shutdown(){stop_.store(true);if(worker_.joinable())worker_.join();if(copyFence_&&copySerial_&&copyFence_->GetCompletedValue()<copySerial_)copyFence_->SetEventOnCompletion(copySerial_,nullptr);}
};
