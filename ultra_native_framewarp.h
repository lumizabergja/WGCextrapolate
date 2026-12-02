#pragma once
#include <windows.h>
#include <d3d12.h>
#include <d3dcompiler.h>
#include <wrl/client.h>
#include <array>
#include <algorithm>
#include <cmath>
#include <cstring>
#include <filesystem>
#include <stdexcept>
#include <string>
#include "pre_fg_warp.h"

// New final-present integration. The captured color is read in place;
// NGX writes a distinct UAV. No speculative image enters NGX history.
class UltraNativeFrameWarp {
    using Resource=Microsoft::WRL::ComPtr<ID3D12Resource>;
    template<class T> using Ptr=Microsoft::WRL::ComPtr<T>;
    static constexpr unsigned Count=2;
    struct Slot {
        Ptr<ID3D12CommandAllocator> alloc;
        Ptr<ID3D12GraphicsCommandList> list;
        UINT64 busy{};
    };
    std::array<Slot,Count> slots_{};
    PreFgWarp native_;
    Resource source_,depth_,motion_,ui_,result_;
    Ptr<ID3D12DescriptorHeap> clearHeap_,sampleHeap_;
    Ptr<ID3D12RootSignature> root_;
    Ptr<ID3D12PipelineState> blit_;
    UINT w_{},h_{},mw_{},mh_{};
    bool scanout_{};
    float scanSeconds_ = 1.0f/320.0f;
    LONGLONG lastPose_{},lastSample_{};
    std::pair<float,float> lastAngles_{};
    float yawVelocity_{},pitchVelocity_{};
    static void Check(HRESULT hr,const char* label) {
        if(FAILED(hr)) throw std::runtime_error(std::string("Native Frame Warp: ")+label+" HRESULT "+std::to_string(static_cast<unsigned>(hr)));
    }
    static void Barrier(ID3D12GraphicsCommandList* list,ID3D12Resource* r,D3D12_RESOURCE_STATES before,D3D12_RESOURCE_STATES after) {
        if(before==after)return;
        D3D12_RESOURCE_BARRIER b{};b.Type=D3D12_RESOURCE_BARRIER_TYPE_TRANSITION;
        b.Transition.pResource=r;b.Transition.Subresource=D3D12_RESOURCE_BARRIER_ALL_SUBRESOURCES;
        b.Transition.StateBefore=before;b.Transition.StateAfter=after;
        list->ResourceBarrier(1,&b);
    }
    static void Texture(ID3D12Device* dev,Resource& out,UINT w,UINT h,DXGI_FORMAT fmt,D3D12_RESOURCE_FLAGS flags,D3D12_RESOURCE_STATES state) {
        D3D12_HEAP_PROPERTIES hp{};hp.Type=D3D12_HEAP_TYPE_DEFAULT;hp.CreationNodeMask=hp.VisibleNodeMask=1;
        D3D12_RESOURCE_DESC rd{};rd.Dimension=D3D12_RESOURCE_DIMENSION_TEXTURE2D;rd.Width=w;rd.Height=h;rd.DepthOrArraySize=1;rd.MipLevels=1;rd.Format=fmt;rd.SampleDesc.Count=1;rd.Flags=flags;
        Check(dev->CreateCommittedResource(&hp,D3D12_HEAP_FLAG_NONE,&rd,state,nullptr,IID_PPV_ARGS(&out)),"create texture");
    }
public:
    static bool FramelessRequested() { wchar_t v[4]{}; return GetEnvironmentVariableW(L"FG_FRAMELESS",v,4)==1 && v[0]==L'1'; }
    void SetRefresh(UINT hz) { if(hz>1)scanSeconds_=1.0f/float(hz); }
    void Init(ID3D12Device* dev,ID3D12CommandQueue* queue,UINT w,UINT h,const std::filesystem::path& directory) {
        if(!dev||!queue||!w||!h)throw std::runtime_error("Native Frame Warp: invalid presenter resources");
        if (w_==w && h_==h && blit_) return;
        scanout_=FramelessRequested();
        w_=w;h_=h;mw_=(w+3)/4;mh_=(h+3)/4;
        if(!scanout_)native_.Initialize(dev,directory);
        // Flat depth and zero screen-space vectors are deliberately labeled estimates.
        // A desktop capture cannot supply the game's actual depth or motion planes.
        Texture(dev,source_,w,h,DXGI_FORMAT_B8G8R8A8_UNORM,D3D12_RESOURCE_FLAG_NONE,D3D12_RESOURCE_STATE_NON_PIXEL_SHADER_RESOURCE);
        Texture(dev,depth_,mw_,mh_,DXGI_FORMAT_R32_FLOAT,D3D12_RESOURCE_FLAG_ALLOW_RENDER_TARGET,D3D12_RESOURCE_STATE_RENDER_TARGET);
        Texture(dev,motion_,mw_,mh_,DXGI_FORMAT_R16G16_FLOAT,D3D12_RESOURCE_FLAG_ALLOW_RENDER_TARGET,D3D12_RESOURCE_STATE_RENDER_TARGET);
        Texture(dev,ui_,w_,h_,DXGI_FORMAT_R8G8B8A8_UNORM,D3D12_RESOURCE_FLAG_ALLOW_RENDER_TARGET,D3D12_RESOURCE_STATE_RENDER_TARGET);
        Texture(dev,result_,w_,h_,DXGI_FORMAT_R8G8B8A8_UNORM,D3D12_RESOURCE_FLAG_ALLOW_UNORDERED_ACCESS,D3D12_RESOURCE_STATE_UNORDERED_ACCESS);
        D3D12_DESCRIPTOR_HEAP_DESC dh{};dh.Type=D3D12_DESCRIPTOR_HEAP_TYPE_RTV;dh.NumDescriptors=3;
        Check(dev->CreateDescriptorHeap(&dh,IID_PPV_ARGS(&clearHeap_)),"clear descriptors");
        for(auto& slot:slots_) {
            Check(dev->CreateCommandAllocator(D3D12_COMMAND_LIST_TYPE_DIRECT,IID_PPV_ARGS(&slot.alloc)),"allocator");
            Check(dev->CreateCommandList(0,D3D12_COMMAND_LIST_TYPE_DIRECT,slot.alloc.Get(),nullptr,IID_PPV_ARGS(&slot.list)),"list");
            Check(slot.list->Close(),"close initial list");
        }
        auto& startup=slots_[0];
        Check(startup.alloc->Reset(),"startup allocator");
        Check(startup.list->Reset(startup.alloc.Get(),nullptr),"startup list");
        auto hnd=clearHeap_->GetCPUDescriptorHandleForHeapStart();
        const UINT stride=dev->GetDescriptorHandleIncrementSize(D3D12_DESCRIPTOR_HEAP_TYPE_RTV);
        const float z[4]={0.999f,0,0,0};const float zero[4]={0,0,0,0};
        ID3D12Resource* textures[]={depth_.Get(),motion_.Get(),ui_.Get()};
        for(UINT i=0;i<3;++i) {
            dev->CreateRenderTargetView(textures[i],nullptr,hnd);
            startup.list->ClearRenderTargetView(hnd,i==0?z:zero,0,nullptr);
            Barrier(startup.list.Get(),textures[i],D3D12_RESOURCE_STATE_RENDER_TARGET,D3D12_RESOURCE_STATE_NON_PIXEL_SHADER_RESOURCE);
            hnd.ptr+=stride;
        }
        Check(startup.list->Close(),"close static planes");
        ID3D12CommandList* initial[]={startup.list.Get()};
        queue->ExecuteCommandLists(1,initial);
        Ptr<ID3D12Fence> fence;Check(dev->CreateFence(0,D3D12_FENCE_FLAG_NONE,IID_PPV_ARGS(&fence)),"startup fence");
        Check(queue->Signal(fence.Get(),1),"startup signal");
        if(fence->GetCompletedValue()<1) {
            HANDLE event=CreateEventW(nullptr,FALSE,FALSE,nullptr);
            if(!event)throw std::runtime_error("Native Frame Warp: startup event");
            HRESULT hr=fence->SetEventOnCompletion(1,event);
            DWORD waited=SUCCEEDED(hr)?WaitForSingleObject(event,5000):WAIT_FAILED;
            CloseHandle(event);Check(hr,"startup completion");
            if(waited!=WAIT_OBJECT_0)throw std::runtime_error("Native Frame Warp: plane clear timed out");
        }
        dh.Type=D3D12_DESCRIPTOR_HEAP_TYPE_CBV_SRV_UAV;dh.NumDescriptors=1;dh.Flags=D3D12_DESCRIPTOR_HEAP_FLAG_SHADER_VISIBLE;
        Check(dev->CreateDescriptorHeap(&dh,IID_PPV_ARGS(&sampleHeap_)),"output SRV heap");
        D3D12_SHADER_RESOURCE_VIEW_DESC srv{};srv.Format=DXGI_FORMAT_R8G8B8A8_UNORM;srv.ViewDimension=D3D12_SRV_DIMENSION_TEXTURE2D;srv.Shader4ComponentMapping=D3D12_DEFAULT_SHADER_4_COMPONENT_MAPPING;srv.Texture2D.MipLevels=1;
        if(scanout_)srv.Format=DXGI_FORMAT_B8G8R8A8_UNORM;
        dev->CreateShaderResourceView(scanout_?source_.Get():result_.Get(),&srv,sampleHeap_->GetCPUDescriptorHandleForHeapStart());
        D3D12_DESCRIPTOR_RANGE range{};range.RangeType=D3D12_DESCRIPTOR_RANGE_TYPE_SRV;range.NumDescriptors=1;
        D3D12_ROOT_PARAMETER param{};param.ParameterType=D3D12_ROOT_PARAMETER_TYPE_DESCRIPTOR_TABLE;param.DescriptorTable={1,&range};param.ShaderVisibility=D3D12_SHADER_VISIBILITY_PIXEL;
        D3D12_ROOT_PARAMETER params[2]={param,{}};
        params[1].ParameterType=D3D12_ROOT_PARAMETER_TYPE_32BIT_CONSTANTS;
        params[1].Constants={0,0,8};params[1].ShaderVisibility=D3D12_SHADER_VISIBILITY_PIXEL;
        D3D12_STATIC_SAMPLER_DESC sampler{};sampler.Filter=D3D12_FILTER_MIN_MAG_MIP_LINEAR;
        sampler.AddressU=sampler.AddressV=sampler.AddressW=D3D12_TEXTURE_ADDRESS_MODE_CLAMP;
        sampler.ComparisonFunc=D3D12_COMPARISON_FUNC_ALWAYS;sampler.MaxAnisotropy=1;
        sampler.MaxLOD=D3D12_FLOAT32_MAX;sampler.ShaderVisibility=D3D12_SHADER_VISIBILITY_PIXEL;
        D3D12_ROOT_SIGNATURE_DESC rs{};rs.NumParameters=scanout_?2:1;rs.pParameters=params;
        rs.NumStaticSamplers=scanout_?1:0;rs.pStaticSamplers=scanout_?&sampler:nullptr;
        rs.Flags=D3D12_ROOT_SIGNATURE_FLAG_ALLOW_INPUT_ASSEMBLER_INPUT_LAYOUT;
        Ptr<ID3DBlob> serialized,error,vs,ps;
        Check(D3D12SerializeRootSignature(&rs,D3D_ROOT_SIGNATURE_VERSION_1,&serialized,&error),"blit root serialization");
        Check(dev->CreateRootSignature(0,serialized->GetBufferPointer(),serialized->GetBufferSize(),IID_PPV_ARGS(&root_)),"blit root");
        static constexpr char shader[]=R"SHADER(
Texture2D<float4> Warped : register(t0);
float4 VS(uint id:SV_VertexID):SV_Position {
    return float4(id==2?3.0:-1.0,id==1?-3.0:1.0,0,1);
}
float4 PS(float4 position:SV_Position):SV_Target {
    return float4(Warped.Load(int3(int2(position.xy),0)).rgb,1.0);
}
SamplerState LinearClamp : register(s0);
cbuffer Scan : register(b0) {
    float yaw,pitch,dyaw,dpitch;
    float tanX,tanY,width,height;
};
float4 PSFrameless(float4 position:SV_Position):SV_Target {
    float2 extent=float2(width,height);
    float2 uv=position.xy/extent;
    float t=saturate(uv.y);
    float2 a=float2(yaw,pitch)+t*float2(dyaw,dpitch);
    float cy=cos(a.x),sy=sin(a.x),cp=cos(a.y),sp=sin(a.y);
    float3 r=float3((2*uv.x-1)*tanX,(1-2*uv.y)*tanY,1);
    r=float3(r.x,cp*r.y-sp*r.z,sp*r.y+cp*r.z);
    r=float3(cy*r.x+sy*r.z,r.y,-sy*r.x+cy*r.z);
    float2 q=float2(r.x/(max(r.z,0.05)*tanX),-r.y/(max(r.z,0.05)*tanY))*0.5+0.5;
    float2 edge=min(q,1-q)*extent;
    float valid=saturate(min(edge.x,edge.y)/8.0)*step(0.05,r.z);
    return float4(lerp(Warped.SampleLevel(LinearClamp,uv,0).rgb,
                       Warped.SampleLevel(LinearClamp,q,0).rgb,valid),1);
}
)SHADER";
        Check(D3DCompile(shader,sizeof(shader)-1,nullptr,nullptr,nullptr,"VS","vs_5_0",D3DCOMPILE_OPTIMIZATION_LEVEL3,0,&vs,&error),"blit VS");
        error.Reset();Check(D3DCompile(shader,sizeof(shader)-1,nullptr,nullptr,nullptr,scanout_?"PSFrameless":"PS","ps_5_0",D3DCOMPILE_OPTIMIZATION_LEVEL3,0,&ps,&error),"blit PS");
        D3D12_GRAPHICS_PIPELINE_STATE_DESC p{};
        p.pRootSignature=root_.Get();p.VS={vs->GetBufferPointer(),vs->GetBufferSize()};p.PS={ps->GetBufferPointer(),ps->GetBufferSize()};
        p.SampleMask=UINT_MAX;p.RasterizerState.FillMode=D3D12_FILL_MODE_SOLID;p.RasterizerState.CullMode=D3D12_CULL_MODE_NONE;p.RasterizerState.DepthClipEnable=TRUE;
        auto& blend=p.BlendState.RenderTarget[0];blend.SrcBlend=D3D12_BLEND_ONE;blend.DestBlend=D3D12_BLEND_ZERO;blend.BlendOp=D3D12_BLEND_OP_ADD;blend.SrcBlendAlpha=D3D12_BLEND_ONE;blend.DestBlendAlpha=D3D12_BLEND_ZERO;blend.BlendOpAlpha=D3D12_BLEND_OP_ADD;blend.LogicOp=D3D12_LOGIC_OP_NOOP;blend.RenderTargetWriteMask=D3D12_COLOR_WRITE_ENABLE_ALL;
        p.DepthStencilState.DepthEnable=FALSE;p.DepthStencilState.DepthWriteMask=D3D12_DEPTH_WRITE_MASK_ZERO;p.DepthStencilState.DepthFunc=D3D12_COMPARISON_FUNC_ALWAYS;
        p.DepthStencilState.FrontFace={D3D12_STENCIL_OP_KEEP,D3D12_STENCIL_OP_KEEP,D3D12_STENCIL_OP_KEEP,D3D12_COMPARISON_FUNC_ALWAYS};p.DepthStencilState.BackFace=p.DepthStencilState.FrontFace;
        p.PrimitiveTopologyType=D3D12_PRIMITIVE_TOPOLOGY_TYPE_TRIANGLE;p.NumRenderTargets=1;p.RTVFormats[0]=DXGI_FORMAT_B8G8R8A8_UNORM;p.SampleDesc.Count=1;
        Check(dev->CreateGraphicsPipelineState(&p,IID_PPV_ARGS(&blit_)),"blit pipeline");
    }
    UINT64 Pending(UINT index,UINT64 completed) const {
        if(index>=Count)throw std::runtime_error("Native Frame Warp: invalid buffer index");
        return slots_[index].busy>completed?slots_[index].busy:0;
    }
    void Submit(ID3D12CommandQueue* queue,ID3D12Fence* fence,UINT64 done,UINT index,ID3D12Resource* back,D3D12_CPU_DESCRIPTOR_HANDLE rtv,LONGLONG timestamp,std::pair<float,float>(*sample)(LONGLONG),float aspect,float vertical,float horizontal,bool fresh) {
        if((!scanout_&&!native_.Ready())||!back||!queue||!fence||index>=Count)throw std::runtime_error("Native Frame Warp: not initialized");
        if(Pending(index,fence->GetCompletedValue()))throw std::runtime_error("Native Frame Warp: allocator still in use");
        auto& slot=slots_[index];auto* list=slot.list.Get();
        Check(slot.alloc->Reset(),"frame allocator");Check(list->Reset(slot.alloc.Get(),nullptr),"frame list");
        if (fresh) {
            Barrier(list,back,D3D12_RESOURCE_STATE_PRESENT,D3D12_RESOURCE_STATE_COPY_SOURCE);
            Barrier(list,source_.Get(),D3D12_RESOURCE_STATE_NON_PIXEL_SHADER_RESOURCE,D3D12_RESOURCE_STATE_COPY_DEST);
            list->CopyResource(source_.Get(),back);
            Barrier(list,source_.Get(),D3D12_RESOURCE_STATE_COPY_DEST,D3D12_RESOURCE_STATE_NON_PIXEL_SHADER_RESOURCE);
            Barrier(list,back,D3D12_RESOURCE_STATE_COPY_SOURCE,D3D12_RESOURCE_STATE_PRESENT);
        }
        if(scanout_) {
            // Sample at the last possible CPU point. Estimate velocity only within the same source anchor.
            LARGE_INTEGER q{},frequency{};QueryPerformanceCounter(&q);QueryPerformanceFrequency(&frequency);
            const auto angles=sample(timestamp);
            if(!fresh && lastPose_==timestamp && q.QuadPart>lastSample_) {
                const float dt=float(double(q.QuadPart-lastSample_)/double(frequency.QuadPart));
                if(dt>=0.0005f && dt<=0.020f) {
                    yawVelocity_=0.5f*yawVelocity_+0.5f*std::clamp((angles.first-lastAngles_.first)/dt,-12.0f,12.0f);
                    pitchVelocity_=0.5f*pitchVelocity_+0.5f*std::clamp((angles.second-lastAngles_.second)/dt,-12.0f,12.0f);
                } else { yawVelocity_=pitchVelocity_=0; }
            } else { yawVelocity_=pitchVelocity_=0; }
            lastPose_=timestamp;lastSample_=q.QuadPart;lastAngles_=angles;
            const float ty=std::tan(std::clamp(vertical,10.0f,170.0f)*0.00872664626f);
            const float tx=horizontal>10 && horizontal<170 ? std::tan(horizontal*0.00872664626f):ty*std::max(0.5f,aspect);
            const float constants[]={angles.first,angles.second,
                std::clamp(yawVelocity_*scanSeconds_,-0.015f,0.015f),
                std::clamp(pitchVelocity_*scanSeconds_,-0.015f,0.015f),tx,ty,float(w_),float(h_)};
            Barrier(list,source_.Get(),D3D12_RESOURCE_STATE_NON_PIXEL_SHADER_RESOURCE,D3D12_RESOURCE_STATE_PIXEL_SHADER_RESOURCE);
            Barrier(list,back,D3D12_RESOURCE_STATE_PRESENT,D3D12_RESOURCE_STATE_RENDER_TARGET);
            list->SetGraphicsRootSignature(root_.Get());list->SetPipelineState(blit_.Get());
            ID3D12DescriptorHeap* heaps[]={sampleHeap_.Get()};list->SetDescriptorHeaps(1,heaps);
            list->SetGraphicsRootDescriptorTable(0,sampleHeap_->GetGPUDescriptorHandleForHeapStart());
            list->SetGraphicsRoot32BitConstants(1,8,constants,0);
            const D3D12_VIEWPORT vp{0,0,float(w_),float(h_),0,1};const D3D12_RECT rect{0,0,LONG(w_),LONG(h_)};
            list->RSSetViewports(1,&vp);list->RSSetScissorRects(1,&rect);list->OMSetRenderTargets(1,&rtv,FALSE,nullptr);
            list->IASetPrimitiveTopology(D3D_PRIMITIVE_TOPOLOGY_TRIANGLELIST);list->DrawInstanced(3,1,0,0);
            Barrier(list,back,D3D12_RESOURCE_STATE_RENDER_TARGET,D3D12_RESOURCE_STATE_PRESENT);
            Barrier(list,source_.Get(),D3D12_RESOURCE_STATE_PIXEL_SHADER_RESOURCE,D3D12_RESOURCE_STATE_NON_PIXEL_SHADER_RESOURCE);
            Check(list->Close(),"scanout list close");ID3D12CommandList* submitted[]={list};queue->ExecuteCommandLists(1,submitted);
            Check(queue->Signal(fence,done),"scanout frame fence");slot.busy=done;
            return;
        }
        PreFgWarp::Frame input{};
        input.registerSource=fresh;input.color=source_.Get();input.transparentUi=ui_.Get();input.depth=depth_.Get();input.motion=motion_.Get();input.output=result_.Get();
        input.colorWidth=w_;input.colorHeight=h_;input.motionWidth=mw_;input.motionHeight=mh_;
        input.captureTimestampQpc=timestamp;input.sampleLatestCamera=sample;input.verticalFovDegrees=vertical;input.horizontalFovDegrees=horizontal;input.gameAspectRatio=aspect;
        input.fixedOutputExtent=true;input.collectMouseTiming=false;input.skipIdentityEvaluation=true;
        const auto actual=native_.WarpRealFrame(list,input);
        if(actual.yawRadians!=0.0f||actual.pitchRadians!=0.0f) {
            Barrier(list,result_.Get(),D3D12_RESOURCE_STATE_UNORDERED_ACCESS,D3D12_RESOURCE_STATE_PIXEL_SHADER_RESOURCE);
            Barrier(list,back,D3D12_RESOURCE_STATE_PRESENT,D3D12_RESOURCE_STATE_RENDER_TARGET);
            list->SetGraphicsRootSignature(root_.Get());list->SetPipelineState(blit_.Get());
            ID3D12DescriptorHeap* heaps[]={sampleHeap_.Get()};list->SetDescriptorHeaps(1,heaps);list->SetGraphicsRootDescriptorTable(0,sampleHeap_->GetGPUDescriptorHandleForHeapStart());
            const D3D12_VIEWPORT vp{0,0,float(w_),float(h_),0,1};const D3D12_RECT rect{0,0,LONG(w_),LONG(h_)};
            list->RSSetViewports(1,&vp);list->RSSetScissorRects(1,&rect);list->OMSetRenderTargets(1,&rtv,FALSE,nullptr);list->IASetPrimitiveTopology(D3D_PRIMITIVE_TOPOLOGY_TRIANGLELIST);list->DrawInstanced(3,1,0,0);
            Barrier(list,back,D3D12_RESOURCE_STATE_RENDER_TARGET,D3D12_RESOURCE_STATE_PRESENT);
            Barrier(list,result_.Get(),D3D12_RESOURCE_STATE_PIXEL_SHADER_RESOURCE,D3D12_RESOURCE_STATE_UNORDERED_ACCESS);
        }else if (!fresh) {
            Barrier(list,source_.Get(),D3D12_RESOURCE_STATE_NON_PIXEL_SHADER_RESOURCE,D3D12_RESOURCE_STATE_COPY_SOURCE);
            Barrier(list,back,D3D12_RESOURCE_STATE_PRESENT,D3D12_RESOURCE_STATE_COPY_DEST);
            list->CopyResource(back,source_.Get());
            Barrier(list,back,D3D12_RESOURCE_STATE_COPY_DEST,D3D12_RESOURCE_STATE_PRESENT);
            Barrier(list,source_.Get(),D3D12_RESOURCE_STATE_COPY_SOURCE,D3D12_RESOURCE_STATE_NON_PIXEL_SHADER_RESOURCE);
        }
        Check(list->Close(),"frame close");ID3D12CommandList* submitted[]={list};queue->ExecuteCommandLists(1,submitted);
        Check(queue->Signal(fence,done),"frame fence");slot.busy=done;
    }
    void Shutdown() {if(!scanout_)native_.Shutdown();}
};
