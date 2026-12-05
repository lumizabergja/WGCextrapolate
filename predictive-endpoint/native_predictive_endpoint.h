#pragma once
// Experimental native future-index request. Both input colors are genuine captured frames; no predicted endpoint.
#include <nvsdk_ngx_helpers_dlssg_d3d.h>
#include <fstream>
#include <sstream>
#include <filesystem>
#include <memory>
#include <algorithm>
#include <cmath>
class NativePredictiveEndpoint {
    ComPtr<ID3D12Device> dev_;
    ComPtr<ID3D12CommandQueue> queue_;
    ComPtr<ID3D12Fence> fence_;
    HANDLE event_{};
    UINT64 serial_{},frameId_{},generated_{};
    UINT w_{},h_{},stride_{};
    NVSDK_NGX_Parameter* params_{};
    NVSDK_NGX_Handle* feature_{};
    bool initialized_{};
    std::ofstream log_;
    ComPtr<ID3D12Resource> real_,future_,mv_,zeroMv_,depth_,prime_,out_;
    ComPtr<ID3D12DescriptorHeap> heap_;
    ComPtr<ID3D12RootSignature> computeRoot_,drawRoot_;
    ComPtr<ID3D12PipelineState> compute_,draw_;
    static constexpr auto Read=D3D12_RESOURCE_STATE_NON_PIXEL_SHADER_RESOURCE;
    static constexpr auto UAV=D3D12_RESOURCE_STATE_UNORDERED_ACCESS;
    void check(NVSDK_NGX_Result r,const char* stage,bool always=false) {
        if(always || r!=NVSDK_NGX_Result_Success)log_<<stage<<" result=0x"<<std::hex<<unsigned(r)<<std::dec<<std::endl;
        if(r!=NVSDK_NGX_Result_Success){std::ostringstream s;s<<stage<<" NGX 0x"<<std::hex<<unsigned(r);throw std::runtime_error(s.str());}
    }
    D3D12_CPU_DESCRIPTOR_HANDLE cpu(UINT i){auto x=heap_->GetCPUDescriptorHandleForHeapStart();x.ptr+=SIZE_T(i)*stride_;return x;}
    D3D12_GPU_DESCRIPTOR_HANDLE gpu(UINT i){auto x=heap_->GetGPUDescriptorHandleForHeapStart();x.ptr+=UINT64(i)*stride_;return x;}
    void srv(ID3D12Resource* r,UINT i){D3D12_SHADER_RESOURCE_VIEW_DESC d{};d.Format=r->GetDesc().Format;d.ViewDimension=D3D12_SRV_DIMENSION_TEXTURE2D;d.Shader4ComponentMapping=D3D12_DEFAULT_SHADER_4_COMPONENT_MAPPING;d.Texture2D.MipLevels=1;dev_->CreateShaderResourceView(r,&d,cpu(i));}
    void uav(ID3D12Resource* r,UINT i){D3D12_UNORDERED_ACCESS_VIEW_DESC d{};d.Format=r->GetDesc().Format;d.ViewDimension=D3D12_UAV_DIMENSION_TEXTURE2D;dev_->CreateUnorderedAccessView(r,nullptr,&d,cpu(i));}
    ComPtr<ID3D12Resource> texture(DXGI_FORMAT fmt,D3D12_RESOURCE_STATES state) {
        D3D12_HEAP_PROPERTIES hp{};hp.Type=D3D12_HEAP_TYPE_DEFAULT;hp.CreationNodeMask=hp.VisibleNodeMask=1;
        D3D12_RESOURCE_DESC d{};d.Dimension=D3D12_RESOURCE_DIMENSION_TEXTURE2D;d.Width=w_;d.Height=h_;d.DepthOrArraySize=1;d.MipLevels=1;d.Format=fmt;d.SampleDesc.Count=1;d.Flags=D3D12_RESOURCE_FLAG_ALLOW_UNORDERED_ACCESS;
        ComPtr<ID3D12Resource> r;HR(dev_->CreateCommittedResource(&hp,D3D12_HEAP_FLAG_NONE,&d,state,nullptr,IID_PPV_ARGS(&r)),"Predictive NGX texture");return r;
    }
    ComPtr<ID3DBlob> compile(const char* code,const char* entry,const char* target){
        ComPtr<ID3DBlob> b,e;HRESULT h=D3DCompile(code,strlen(code),nullptr,nullptr,nullptr,entry,target,D3DCOMPILE_OPTIMIZATION_LEVEL3,0,&b,&e);
        if(FAILED(h))throw std::runtime_error(std::string("Predictive NGX shader: ")+(e?(const char*)e->GetBufferPointer():"compile failed"));return b;
    }
    void root(const D3D12_ROOT_SIGNATURE_DESC& d,ComPtr<ID3D12RootSignature>& r){ComPtr<ID3DBlob> b,e;HR(D3D12SerializeRootSignature(&d,D3D_ROOT_SIGNATURE_VERSION_1,&b,&e),"Predictive NGX root serialize");HR(dev_->CreateRootSignature(0,b->GetBufferPointer(),b->GetBufferSize(),IID_PPV_ARGS(&r)),"Predictive NGX root");}
    void wait(){HR(queue_->Signal(fence_.Get(),++serial_),"Predictive NGX signal");HR(fence_->SetEventOnCompletion(serial_,event_),"Predictive NGX fence event");if(WaitForSingleObject(event_,10000)!=WAIT_OBJECT_0)throw std::runtime_error("Predictive NGX GPU timeout");HR(dev_->GetDeviceRemovedReason(),"Predictive NGX device removed");}
    void submitAndReset(ID3D12GraphicsCommandList* l,ID3D12CommandAllocator* a){HR(l->Close(),"Predictive NGX prime close");ID3D12CommandList* ls[]={l};queue_->ExecuteCommandLists(1,ls);wait();HR(a->Reset(),"Predictive NGX prime allocator");HR(l->Reset(a,nullptr),"Predictive NGX prime reset");}
    void evaluate(ID3D12GraphicsCommandList* l,ID3D12Resource* color,ID3D12Resource* motion,ID3D12Resource* output,bool reset,UINT temporalIndex){
        NVSDK_NGX_D3D12_DLSSG_Eval_Params e{};e.pBackbuffer=color;e.pDepth=depth_.Get();e.pMVecs=motion;e.pOutputInterpFrame=output;
        NVSDK_NGX_DLSSG_Opt_Eval_Params o{};for(int i=0;i<4;++i){o.cameraViewToClip[i][i]=o.clipToCameraView[i][i]=o.clipToLensClip[i][i]=o.clipToPrevClip[i][i]=o.prevClipToClip[i][i]=1.f;}
        o.cameraUp[1]=1;o.cameraRight[0]=1;o.cameraFwd[2]=1;o.cameraNear=.1f;o.cameraFar=100.f;o.cameraFOV=1.f;o.cameraAspectRatio=float(w_)/h_;o.orthoProjection=true;o.cameraMotionIncluded=true;o.motionVectorsDilated=true;
        o.mvecScale[0]=1.f/w_;o.mvecScale[1]=1.f/h_;o.mvecsSubrectSize={w_,h_};o.depthSubrectSize={w_,h_};o.backbufferSubrectSize={w_,h_};o.outputInterpSubrectSize={w_,h_};o.multiFrameCount=5;o.multiFrameIndex=temporalIndex;o.reset=reset;
        params_->Set(NVSDK_NGX_DLSSG_Parameter_BackbufferFrameID,(unsigned long long)++frameId_);
        check(NGX_D3D12_EVALUATE_DLSSG(l,feature_,params_,&e,&o),reset?"prime previous real":"evaluate native zero-motion interpolation",generated_<2);
    }
public:
    ~NativePredictiveEndpoint(){Shutdown();}
    void Init(ID3D12Device* dev,ID3D12CommandQueue* queue,UINT w,UINT h){
        dev_=dev;queue_=queue;w_=w;h_=h;
        wchar_t path[32768]{};GetModuleFileNameW(nullptr,path,32768);const auto dir=std::filesystem::path(path).parent_path();
        log_.open(dir/"FG-Predictive-DLSSG.log",std::ios::trunc);
        log_<<"Direct NGX zero-motion interpolation diagnostic. Native "<<w_<<"x"<<h_<<"; Preset C requested; previous and latest REAL inputs only; valid index; zero motion vectors; NOT extrapolation; no fallback."<<std::endl;
        const auto featureDll=dir/L"nvngx_dlssg.dll";
        if(!std::filesystem::is_regular_file(featureDll))throw std::runtime_error("Missing nvngx_dlssg.dll beside FG.exe; extract the complete Preset C package.");
        const wchar_t* paths[]={dir.c_str()};
        NVSDK_NGX_FeatureCommonInfo info{};
        info.PathListInfo.Path=paths;info.PathListInfo.Length=1;
        info.LoggingInfo.MinimumLoggingLevel=NVSDK_NGX_LOGGING_LEVEL_VERBOSE;
        check(NVSDK_NGX_D3D12_Init_with_ProjectID("a0541640-251a-4b50-9d83-f78725f3c647",NVSDK_NGX_ENGINE_TYPE_CUSTOM,"TemporalIndexProbe",dir.c_str(),dev_.Get(),&info),"NGX init",true);initialized_=true;
        check(NVSDK_NGX_D3D12_GetCapabilityParameters(&params_),"capability parameters",true);
        int available=0;check(params_->Get(NVSDK_NGX_Parameter_FrameGeneration_Available,&available),"FG availability",true);
        if(!available){
            unsigned int initResult=0,needsDriver=0,major=0,minor=0;
            const auto resultQuery=params_->Get("FrameGeneration.FeatureInitResult",&initResult);
            params_->Get("FrameGeneration.NeedsUpdatedDriver",&needsDriver);
            params_->Get("FrameGeneration.MinDriverVersionMajor",&major);
            params_->Get("FrameGeneration.MinDriverVersionMinor",&minor);
            std::ostringstream detail;
            detail<<"Native DLSS-G unavailable: FeatureInitResult=0x"<<std::hex<<initResult<<" (query=0x"<<unsigned(resultQuery)<<")"<<std::dec<<", needsDriver="<<needsDriver<<", minDriver="<<major<<"."<<minor<<"; no fallback.";
            log_<<detail.str()<<std::endl;throw std::runtime_error(detail.str());
        }
        HR(dev_->CreateFence(0,D3D12_FENCE_FLAG_NONE,IID_PPV_ARGS(&fence_)),"Predictive NGX fence");
        event_=CreateEventW(nullptr,FALSE,FALSE,nullptr);if(!event_)throw std::runtime_error("Predictive NGX event failed");
        ComPtr<ID3D12CommandAllocator> a;ComPtr<ID3D12GraphicsCommandList> l;
        HR(dev_->CreateCommandAllocator(D3D12_COMMAND_LIST_TYPE_DIRECT,IID_PPV_ARGS(&a)),"Predictive NGX init allocator");
        HR(dev_->CreateCommandList(0,D3D12_COMMAND_LIST_TYPE_DIRECT,a.Get(),nullptr,IID_PPV_ARGS(&l)),"Predictive NGX init list");
        NVSDK_NGX_DLSSG_Create_Params c{};c.Width=w_;c.Height=h_;c.RenderWidth=w_;c.RenderHeight=h_;c.NativeBackbufferFormat=DXGI_FORMAT_R8G8B8A8_UNORM;
        params_->Set("DLSSG.UserInterfaceRecompositionEnabled",0u);
        params_->Set("DLSSG.LiteCandidateBlendingEnabled",1u);
        check(NGX_D3D12_CREATE_DLSSG(l.Get(),1,1,&feature_,params_,&c),"create native DLSS-G (Preset C requested)",true);
        HR(l->Close(),"Predictive NGX init close");ID3D12CommandList* ls[]={l.Get()};queue_->ExecuteCommandLists(1,ls);wait();
        real_=texture(DXGI_FORMAT_R8G8B8A8_UNORM,Read);future_=texture(DXGI_FORMAT_R8G8B8A8_UNORM,Read);
        mv_=texture(DXGI_FORMAT_R16G16_FLOAT,Read);zeroMv_=texture(DXGI_FORMAT_R16G16_FLOAT,Read);depth_=texture(DXGI_FORMAT_R32_FLOAT,Read);
        prime_=texture(DXGI_FORMAT_R8G8B8A8_UNORM,UAV);out_=texture(DXGI_FORMAT_R8G8B8A8_UNORM,UAV);
        D3D12_DESCRIPTOR_HEAP_DESC hd{};hd.Type=D3D12_DESCRIPTOR_HEAP_TYPE_CBV_SRV_UAV;hd.NumDescriptors=10;hd.Flags=D3D12_DESCRIPTOR_HEAP_FLAG_SHADER_VISIBLE;
        HR(dev_->CreateDescriptorHeap(&hd,IID_PPV_ARGS(&heap_)),"Predictive NGX descriptors");stride_=dev_->GetDescriptorHandleIncrementSize(hd.Type);
        uav(real_.Get(),3);uav(future_.Get(),4);uav(mv_.Get(),5);uav(zeroMv_.Get(),6);uav(depth_.Get(),7);srv(out_.Get(),8);uav(out_.Get(),9);
        D3D12_DESCRIPTOR_RANGE ranges[2]{};ranges[0].RangeType=D3D12_DESCRIPTOR_RANGE_TYPE_SRV;ranges[0].NumDescriptors=3;ranges[0].OffsetInDescriptorsFromTableStart=0;ranges[1].RangeType=D3D12_DESCRIPTOR_RANGE_TYPE_UAV;ranges[1].NumDescriptors=5;ranges[1].OffsetInDescriptorsFromTableStart=3;
        D3D12_ROOT_PARAMETER p[2]{};p[0].ParameterType=D3D12_ROOT_PARAMETER_TYPE_DESCRIPTOR_TABLE;p[0].DescriptorTable={2,ranges};p[1].ParameterType=D3D12_ROOT_PARAMETER_TYPE_32BIT_CONSTANTS;p[1].Constants.Num32BitValues=5;
        D3D12_ROOT_SIGNATURE_DESC rs{};rs.NumParameters=2;rs.pParameters=p;root(rs,computeRoot_);
        static const char cs[]=R"HLSL(
Texture2D<float4> previous:register(t0);Texture2D<float4> latest:register(t1);Texture2D<float2> flow:register(t2);
RWTexture2D<float4> realOut:register(u0);RWTexture2D<float4> futureOut:register(u1);RWTexture2D<float2> mv:register(u2);RWTexture2D<float2> zeroMv:register(u3);RWTexture2D<float> depth:register(u4);
cbuffer C:register(b0){uint w;uint h;uint fw;uint fh;float horizon;};
[numthreads(8,8,1)] void CS(uint3 tid:SV_DispatchThreadID){
 if(tid.x>=w||tid.y>=h)return;uint2 p=tid.xy;float2 uv=(float2(p)+.5)/float2(w,h);
 uint2 c=min(uint2(uv*float2(fw,fh)),uint2(fw-1,fh-1));
 realOut[p]=previous.Load(int3(p,0));futureOut[p]=latest.Load(int3(p,0));
 mv[p]=0;zeroMv[p]=0;depth[p]=.5;
}
)HLSL";
        auto cb=compile(cs,"CS","cs_5_0");D3D12_COMPUTE_PIPELINE_STATE_DESC cd{};cd.pRootSignature=computeRoot_.Get();cd.CS={cb->GetBufferPointer(),cb->GetBufferSize()};HR(dev_->CreateComputePipelineState(&cd,IID_PPV_ARGS(&compute_)),"Predictive NGX compute PSO");
        D3D12_DESCRIPTOR_RANGE range{};range.RangeType=D3D12_DESCRIPTOR_RANGE_TYPE_SRV;range.NumDescriptors=1;
        D3D12_ROOT_PARAMETER dp{};dp.ParameterType=D3D12_ROOT_PARAMETER_TYPE_DESCRIPTOR_TABLE;dp.DescriptorTable={1,&range};dp.ShaderVisibility=D3D12_SHADER_VISIBILITY_PIXEL;
        D3D12_ROOT_SIGNATURE_DESC dr{};dr.NumParameters=1;dr.pParameters=&dp;dr.Flags=D3D12_ROOT_SIGNATURE_FLAG_ALLOW_INPUT_ASSEMBLER_INPUT_LAYOUT;root(dr,drawRoot_);
        static const char ds[]=R"HLSL(
Texture2D<float4> result:register(t0);
float4 VS(uint i:SV_VertexID):SV_Position{float2 v=float2((i<<1)&2,i&2);return float4(v*float2(2,-2)+float2(-1,1),0,1);}
float4 PS(float4 p:SV_Position):SV_Target{return result.Load(int3(int2(p.xy),0));}
)HLSL";
        auto vs=compile(ds,"VS","vs_5_0"),ps=compile(ds,"PS","ps_5_0");D3D12_GRAPHICS_PIPELINE_STATE_DESC gd{};gd.pRootSignature=drawRoot_.Get();gd.VS={vs->GetBufferPointer(),vs->GetBufferSize()};gd.PS={ps->GetBufferPointer(),ps->GetBufferSize()};for(auto& rt:gd.BlendState.RenderTarget)rt.RenderTargetWriteMask=D3D12_COLOR_WRITE_ENABLE_ALL;gd.SampleMask=UINT_MAX;gd.RasterizerState.FillMode=D3D12_FILL_MODE_SOLID;gd.RasterizerState.CullMode=D3D12_CULL_MODE_NONE;gd.RasterizerState.DepthClipEnable=TRUE;gd.DepthStencilState.DepthEnable=FALSE;gd.DepthStencilState.StencilEnable=FALSE;gd.PrimitiveTopologyType=D3D12_PRIMITIVE_TOPOLOGY_TYPE_TRIANGLE;gd.NumRenderTargets=1;gd.RTVFormats[0]=DXGI_FORMAT_B8G8R8A8_UNORM;gd.SampleDesc.Count=1;HR(dev_->CreateGraphicsPipelineState(&gd,IID_PPV_ARGS(&draw_)),"Predictive NGX output PSO");
        log_<<"Native feature ready. Two submissions per generated frame; synchronous priming, not a low-latency guarantee."<<std::endl;
    }
    void Generate(ID3D12GraphicsCommandList* l,ID3D12CommandAllocator* a,ID3D12Resource* previous,ID3D12Resource* latest,ID3D12Resource* endpoint,ID3D12Resource* flow,D3D12_CPU_DESCRIPTOR_HANDLE rtv,float horizon,UINT fw,UINT fh){
        if(!feature_)throw std::runtime_error("Predictive NGX not initialized; no fallback.");
        if(endpoint->GetDesc().Width!=w_||endpoint->GetDesc().Height!=h_||endpoint->GetDesc().Format!=DXGI_FORMAT_B8G8R8A8_UNORM)throw std::runtime_error("Predictive NGX requires native resolution BGRA swapchain; no fallback.");
        srv(previous,0);srv(latest,1);srv(flow,2);
        if(!std::isfinite(horizon) || horizon<=0.f)throw std::runtime_error("Invalid native future horizon");
        const UINT temporalIndex=static_cast<UINT>(std::clamp(std::lround(horizon*6.f),1l,5l));
        for(auto* t:{real_.Get(),future_.Get(),mv_.Get(),zeroMv_.Get(),depth_.Get()})Transition(l,t,Read,UAV);
        ID3D12DescriptorHeap* heaps[]={heap_.Get()};l->SetDescriptorHeaps(1,heaps);l->SetComputeRootSignature(computeRoot_.Get());l->SetPipelineState(compute_.Get());l->SetComputeRootDescriptorTable(0,gpu(0));
        struct {UINT w,h,fw,fh;float horizon;} constants{w_,h_,fw,fh,horizon};l->SetComputeRoot32BitConstants(1,5,&constants,0);l->Dispatch((w_+7)/8,(h_+7)/8,1);
        for(auto* t:{real_.Get(),future_.Get(),mv_.Get(),zeroMv_.Get(),depth_.Get()})Transition(l,t,UAV,Read);
        evaluate(l,real_.Get(),zeroMv_.Get(),prime_.Get(),true,1);
        // Separate submission + completion, as in the working direct probe. No temporal state reused from a predicted frame.
        submitAndReset(l,a);
        l->SetDescriptorHeaps(1,heaps);const float sentinel[]={1,0,1,1};l->ClearUnorderedAccessViewFloat(gpu(9),cpu(9),out_.Get(),sentinel,0,nullptr);
        D3D12_RESOURCE_BARRIER ub{};ub.Type=D3D12_RESOURCE_BARRIER_TYPE_UAV;ub.UAV.pResource=out_.Get();l->ResourceBarrier(1,&ub);
        log_<<"Requesting interpolation index="<<temporalIndex<<" count=5 (zero motion input; interpolation diagnostic)"<<std::endl;
        evaluate(l,future_.Get(),zeroMv_.Get(),out_.Get(),false,temporalIndex);
        Transition(l,out_.Get(),UAV,D3D12_RESOURCE_STATE_PIXEL_SHADER_RESOURCE);
        Transition(l,endpoint,D3D12_RESOURCE_STATE_COMMON,D3D12_RESOURCE_STATE_RENDER_TARGET);
        l->SetDescriptorHeaps(1,heaps);l->SetGraphicsRootSignature(drawRoot_.Get());l->SetPipelineState(draw_.Get());l->SetGraphicsRootDescriptorTable(0,gpu(8));
        D3D12_VIEWPORT vp{0,0,float(w_),float(h_),0,1};D3D12_RECT sc{0,0,LONG(w_),LONG(h_)};l->RSSetViewports(1,&vp);l->RSSetScissorRects(1,&sc);l->OMSetRenderTargets(1,&rtv,FALSE,nullptr);l->IASetPrimitiveTopology(D3D_PRIMITIVE_TOPOLOGY_TRIANGLELIST);l->DrawInstanced(3,1,0,0);
        Transition(l,endpoint,D3D12_RESOURCE_STATE_RENDER_TARGET,D3D12_RESOURCE_STATE_COMMON);Transition(l,out_.Get(),D3D12_RESOURCE_STATE_PIXEL_SHADER_RESOURCE,UAV);
        ++generated_;if(generated_<=4||generated_%64==0)log_<<"recorded_native_generated="<<generated_<<" requested_interpolation_index="<<temporalIndex<<" requested_t="<<float(temporalIndex)/6.f<<" (interpolation, not prediction)"<<std::endl;
    }
    void Shutdown() noexcept {
        if(feature_){NVSDK_NGX_D3D12_ReleaseFeature(feature_);feature_=nullptr;}
        if(params_){NVSDK_NGX_D3D12_DestroyParameters(params_);params_=nullptr;}
        if(initialized_){NVSDK_NGX_D3D12_Shutdown1(dev_.Get());initialized_=false;}
        if(event_){CloseHandle(event_);event_=nullptr;}
        if(log_.is_open())log_<<"session_end native_generated_recorded="<<generated_<<std::endl;
    }
};
