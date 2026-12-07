#pragma once
// Separate D3D12 hardware OFA session for generated presentations.
// All resources belong to our own presenter. Neither game nor original
// real-frame CUDA history is touched.
#include "jf_original.h"
#include "nvOpticalFlowD3D12.h"
#include <array>
#include <vector>

class JfGeneratedOFA {
    HMODULE lib_{};
    NV_OF_D3D12_API_FUNCTION_LIST fn_{};
    NvOFHandle session_{};
    NvOFGPUBufferHandle input_[2]{},output_{};
    ComPtr<ID3D12Resource> gray_[2],compact_,dense_;
    ComPtr<ID3D12Fence> ready_,done_,reg_;
    ComPtr<ID3D12CommandQueue> queue_;
    UINT64 serial_{},pending_{},regValue_{};
    UINT w_{},h_{},gw_{},gh_{},fw_{},fh_{},dw_{},dh_{};
    jf::Compute grayPass_,expand_;
    static void Check(NV_OF_STATUS st,const char* where){
        if(st!=NV_OF_SUCCESS)throw std::runtime_error(std::string("Generated-frame NVOFA ")+where+" status="+std::to_string(int(st)));
    }
    static void Wait(ID3D12Fence* f,UINT64 val){
        if(!f||f->GetCompletedValue()>=val)return;
        HANDLE ev=CreateEventW(nullptr,FALSE,FALSE,nullptr);
        if(!ev)throw std::runtime_error("Generated NVOFA fence event");
        HRESULT hr=f->SetEventOnCompletion(val,ev);
        DWORD result=SUCCEEDED(hr)?WaitForSingleObject(ev,5000):WAIT_FAILED;
        CloseHandle(ev);
        if(result!=WAIT_OBJECT_0)throw std::runtime_error("Generated NVOFA fence timeout");
    }
    static ComPtr<ID3D12Resource> Texture(ID3D12Device* d,UINT w,UINT h,DXGI_FORMAT fmt,D3D12_RESOURCE_FLAGS flags){
        D3D12_HEAP_PROPERTIES hp{};hp.Type=D3D12_HEAP_TYPE_DEFAULT;hp.CreationNodeMask=hp.VisibleNodeMask=1;
        D3D12_RESOURCE_DESC desc{};desc.Dimension=D3D12_RESOURCE_DIMENSION_TEXTURE2D;
        desc.Width=w;desc.Height=h;desc.DepthOrArraySize=desc.MipLevels=1;
        desc.Format=fmt;desc.SampleDesc.Count=1;desc.Flags=flags;
        ComPtr<ID3D12Resource> r;
        HR(d->CreateCommittedResource(&hp,D3D12_HEAP_FLAG_NONE,&desc,D3D12_RESOURCE_STATE_COMMON,nullptr,IID_PPV_ARGS(&r)),"Generated OFA texture");
        return r;
    }
    void Register(ID3D12Resource* tex,NvOFGPUBufferHandle& handle){
        NV_OF_REGISTER_RESOURCE_PARAMS_D3D12 p{};p.resource=tex;p.hOFGpuBuffer=&handle;
        p.inputFencePoint={reg_.Get(),regValue_};
        p.outputFencePoint={reg_.Get(),regValue_+1};
        Check(fn_.nvOFRegisterResourceD3D12(session_,&p),"register");
        Wait(reg_.Get(),++regValue_);
        if(!handle)throw std::runtime_error("Generated NVOFA null registered handle");
    }
    inline static constexpr char Gray[]=R"GENOFA(
Texture2D<float4> src:register(t0);
RWTexture2D<float> dst:register(u0);
cbuffer C:register(b0){uint w,h,gw,gh;};
[numthreads(8,8,1)]
void CSMain(uint3 id:SV_DispatchThreadID){
 if(id.x>=gw||id.y>=gh)return;
 uint2 p=id.xy*2;
 float3 c=0;uint n=0;
 [unroll]for(uint y=0;y<2;++y)[unroll]for(uint x=0;x<2;++x){
   uint2 q=p+uint2(x,y);
   if(q.x<w&&q.y<h){c+=src.Load(int3(q,0)).rgb;++n;}
 }
 dst[id.xy]=dot(c/max(n,1u),float3(.2126,.7152,.0722));
}
)GENOFA";
    inline static constexpr char Expand[]=R"GENOFA(
Texture2D<int2> flow:register(t0);
RWTexture2D<float2> dst:register(u0);
cbuffer C:register(b0){uint fw,fh,gw,gh,dw,dh;};
[numthreads(8,8,1)]
void CSMain(uint3 id:SV_DispatchThreadID){
 if(id.x>=dw||id.y>=dh)return;
 const float2 q=(float2(id.xy)+.5)*float2(gw,gh)/float2(dw,dh)/2.-.5;
 const int2 a=int2(floor(q)),lim=int2(fw-1,fh-1);
 const float2 f=frac(q);
 const float2 x0=lerp(float2(flow.Load(int3(clamp(a,0,lim),0))),float2(flow.Load(int3(clamp(a+int2(1,0),0,lim),0))),f.x);
 const float2 x1=lerp(float2(flow.Load(int3(clamp(a+int2(0,1),0,lim),0))),float2(flow.Load(int3(clamp(a+int2(1,1),0,lim),0))),f.x);
 dst[id.xy]=lerp(x0,x1,f.y)/32.*float2(dw,dh)/float2(gw,gh);
}
)GENOFA";
public:
    ~JfGeneratedOFA(){Shutdown();}
    void Init(ID3D12Device* dev,ID3D12CommandQueue* queue,ID3D12Resource* real0,ID3D12Resource* real1,ID3D12Resource* generated,UINT dw,UINT dh){
        queue_=queue;dw_=dw;dh_=dh;
        auto desc=generated->GetDesc();w_=UINT(desc.Width);h_=desc.Height;
        gw_=(w_+1)/2;gh_=(h_+1)/2;fw_=(gw_+1)/2;fh_=(gh_+1)/2;
        lib_=LoadLibraryExW(L"nvofapi64.dll",nullptr,LOAD_LIBRARY_SEARCH_SYSTEM32);
        if(!lib_)throw std::runtime_error("Generated NVOFA: driver library missing");
        using Creator=NV_OF_STATUS(NVOFAPI*)(uint32_t,NV_OF_D3D12_API_FUNCTION_LIST*);
        auto create=reinterpret_cast<Creator>(GetProcAddress(lib_,"NvOFAPICreateInstanceD3D12"));
        if(!create)throw std::runtime_error("Generated NVOFA: D3D12 entry point missing");
        Check(create(NV_OF_API_VERSION,&fn_),"API");
        if(!fn_.nvCreateOpticalFlowD3D12||!fn_.nvOFInit||!fn_.nvOFRegisterResourceD3D12||
           !fn_.nvOFUnregisterResourceD3D12||!fn_.nvOFExecuteD3D12||!fn_.nvOFDestroy||
           !fn_.nvOFGetSurfaceFormatCountD3D12||!fn_.nvOFGetSurfaceFormatD3D12||!fn_.nvOFGetCaps)
            throw std::runtime_error("Generated NVOFA: incomplete D3D12 interface");
        Check(fn_.nvCreateOpticalFlowD3D12(dev,&session_),"second session");
        if(!session_)throw std::runtime_error("Generated NVOFA: null session");
        uint32_t gridCount=0;
        Check(fn_.nvOFGetCaps(session_,NV_OF_CAPS_SUPPORTED_OUTPUT_GRID_SIZES,nullptr,&gridCount),"grid caps count");
        if(!gridCount)throw std::runtime_error("Every-frame NVOFA: no output grids");
        std::vector<uint32_t> grids(gridCount);
        Check(fn_.nvOFGetCaps(session_,NV_OF_CAPS_SUPPORTED_OUTPUT_GRID_SIZES,grids.data(),&gridCount),"grid caps");
        if(std::find(grids.begin(),grids.end(),2u)==grids.end())
            throw std::runtime_error("Every-frame NVOFA: strict 2x2 output grid unsupported");
        auto supports=[&](NV_OF_BUFFER_USAGE usage,DXGI_FORMAT fmt){
            uint32_t n=0;Check(fn_.nvOFGetSurfaceFormatCountD3D12(session_,usage,NV_OF_MODE_OPTICALFLOW,&n),"format count");
            if(!n)return false;
            std::vector<DXGI_FORMAT> f(n);
            Check(fn_.nvOFGetSurfaceFormatD3D12(session_,usage,NV_OF_MODE_OPTICALFLOW,f.data()),"formats");
            return std::find(f.begin(),f.end(),fmt)!=f.end();
        };
        if(!supports(NV_OF_BUFFER_USAGE_INPUT,DXGI_FORMAT_R8_UNORM)||
           !supports(NV_OF_BUFFER_USAGE_OUTPUT,DXGI_FORMAT_R16G16_SINT))
            throw std::runtime_error("Generated NVOFA: driver lacks D3D12 grayscale/RG16S flow format");
        NV_OF_INIT_PARAMS init{};init.width=gw_;init.height=gh_;
        init.outGridSize=NV_OF_OUTPUT_VECTOR_GRID_SIZE_2;
        init.hintGridSize=NV_OF_HINT_VECTOR_GRID_SIZE_UNDEFINED;
        init.mode=NV_OF_MODE_OPTICALFLOW;init.perfLevel=NV_OF_PERF_LEVEL_FAST;
        init.enableExternalHints=NV_OF_FALSE;init.enableOutputCost=NV_OF_FALSE;
        init.predDirection=NV_OF_PRED_DIRECTION_FORWARD;init.inputBufferFormat=NV_OF_BUFFER_FORMAT_GRAYSCALE8;
        Check(fn_.nvOFInit(session_,&init),"2x2 FAST grayscale init (no fallback)");
        HR(dev->CreateFence(0,D3D12_FENCE_FLAG_NONE,IID_PPV_ARGS(&ready_)),"Generated NVOFA ready fence");
        HR(dev->CreateFence(0,D3D12_FENCE_FLAG_NONE,IID_PPV_ARGS(&done_)),"Generated NVOFA done fence");
        HR(dev->CreateFence(0,D3D12_FENCE_FLAG_NONE,IID_PPV_ARGS(&reg_)),"Generated NVOFA registration fence");
        for(UINT i=0;i<2;++i){
            gray_[i]=Texture(dev,gw_,gh_,DXGI_FORMAT_R8_UNORM,D3D12_RESOURCE_FLAGS(D3D12_RESOURCE_FLAG_ALLOW_UNORDERED_ACCESS|D3D12_RESOURCE_FLAG_ALLOW_SIMULTANEOUS_ACCESS));
            Register(gray_[i].Get(),input_[i]);
        }
        compact_=Texture(dev,fw_,fh_,DXGI_FORMAT_R16G16_SINT,D3D12_RESOURCE_FLAG_NONE);
        Register(compact_.Get(),output_);
        dense_=jf::Tex(dev,dw_,dh_,DXGI_FORMAT_R16G16_FLOAT,D3D12_RESOURCE_STATE_NON_PIXEL_SHADER_RESOURCE);
        grayPass_.Init(dev,Gray,4,5);
        grayPass_.Bind(dev,0,real0,gray_[0].Get());grayPass_.Bind(dev,1,real1,gray_[0].Get());
        grayPass_.Bind(dev,2,generated,gray_[0].Get());
        grayPass_.Bind(dev,3,real0,gray_[1].Get());grayPass_.Bind(dev,4,real1,gray_[1].Get());
        expand_.Init(dev,Expand,6,1);expand_.Bind(dev,0,compact_.Get(),dense_.Get());
    }
    void RecordInput(ID3D12GraphicsCommandList* l,UINT current,UINT reference){
        struct {UINT w,h,gw,gh;} c{w_,h_,gw_,gh_};
        for(UINT i=0;i<2;++i)jf::Barrier(l,gray_[i].Get(),D3D12_RESOURCE_STATE_COMMON,D3D12_RESOURCE_STATE_UNORDERED_ACCESS);
        grayPass_.Run(l,current,&c,gw_,gh_);grayPass_.Run(l,3+reference,&c,gw_,gh_);
        for(UINT i=0;i<2;++i)jf::Barrier(l,gray_[i].Get(),D3D12_RESOURCE_STATE_UNORDERED_ACCESS,D3D12_RESOURCE_STATE_COMMON);
    }
    // Called after prep commands have been queued. OFA waits on prep; the
    // final queue waits on OFA. No CPU fence wait in the presentation loop.
    void Execute(ID3D12CommandQueue* q){
        const UINT64 value=++serial_;
        HR(q->Signal(ready_.Get(),value),"Generated NVOFA input signal");
        NV_OF_FENCE_POINT point{ready_.Get(),value},signal{done_.Get(),value};
        NV_OF_EXECUTE_INPUT_PARAMS_D3D12 in{};in.inputFrame=input_[0];in.referenceFrame=input_[1];
        in.disableTemporalHints=NV_OF_TRUE;in.numFencePoints=1;in.fencePoint=&point;
        NV_OF_EXECUTE_OUTPUT_PARAMS_D3D12 out{};out.outputBuffer=output_;out.fencePoint=&signal;
        Check(fn_.nvOFExecuteD3D12(session_,&in,&out),"generated pair execute");
        pending_=value;
        HR(q->Wait(done_.Get(),value),"Generated NVOFA output wait");
    }
    ID3D12Resource* RecordExpand(ID3D12GraphicsCommandList* l){
        struct {UINT fw,fh,gw,gh,dw,dh;} c{fw_,fh_,gw_,gh_,dw_,dh_};
        const auto read=D3D12_RESOURCE_STATE_NON_PIXEL_SHADER_RESOURCE;
        jf::Barrier(l,compact_.Get(),D3D12_RESOURCE_STATE_COMMON,read);
        jf::Barrier(l,dense_.Get(),read,D3D12_RESOURCE_STATE_UNORDERED_ACCESS);
        expand_.Run(l,0,&c,dw_,dh_);
        jf::Barrier(l,dense_.Get(),D3D12_RESOURCE_STATE_UNORDERED_ACCESS,read);
        jf::Barrier(l,compact_.Get(),read,D3D12_RESOURCE_STATE_COMMON);
        return dense_.Get();
    }
    void Shutdown()noexcept{
        try{
            Wait(done_.Get(),pending_);
            if(queue_&&ready_){const UINT64 n=++serial_;if(SUCCEEDED(queue_->Signal(ready_.Get(),n)))Wait(ready_.Get(),n);}
        }catch(...){}
        if(session_&&fn_.nvOFUnregisterResourceD3D12){
            for(auto& x:input_)if(x){NV_OF_UNREGISTER_RESOURCE_PARAMS_D3D12 p{};p.hOFGpuBuffer=x;fn_.nvOFUnregisterResourceD3D12(&p);x=nullptr;}
            if(output_){NV_OF_UNREGISTER_RESOURCE_PARAMS_D3D12 p{};p.hOFGpuBuffer=output_;fn_.nvOFUnregisterResourceD3D12(&p);output_=nullptr;}
        }
        if(session_&&fn_.nvOFDestroy)fn_.nvOFDestroy(session_);
        session_=nullptr;if(lib_)FreeLibrary(lib_);lib_=nullptr;queue_.Reset();ready_.Reset();done_.Reset();reg_.Reset();
        for(auto& r:gray_)r.Reset();compact_.Reset();dense_.Reset();
        serial_=pending_=regValue_=0;
    }
};
