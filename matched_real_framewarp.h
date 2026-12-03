#pragma once
#include <windows.h>
#include <d3d12.h>
#include <d3dcompiler.h>
#include <wrl/client.h>
#include <array>
#include <filesystem>
#include <stdexcept>
#include <string>
#include "pre_fg_warp.h"
#include "fg_pair_depth.h"

// New final-present integration. The captured color is read in place;
// NGX writes a distinct UAV. No speculative image enters NGX history.
class MatchedRealFrameWarp {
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
    FgPairDepth depthWorker_;
    static constexpr auto depthRead=static_cast<D3D12_RESOURCE_STATES>(static_cast<UINT>(D3D12_RESOURCE_STATE_PIXEL_SHADER_RESOURCE)|static_cast<UINT>(D3D12_RESOURCE_STATE_NON_PIXEL_SHADER_RESOURCE));
    Ptr<ID3D12RootSignature> motionRoot_;
    Ptr<ID3D12PipelineState> motionPSO_;
    Ptr<ID3D12DescriptorHeap> motionHeap_;
    UINT motionStride_{},motionSlots_{};
    UINT64 lastSubmit_{};
    LONGLONG registeredStamp_{};
    float yaw_{},pitch_{};
    Resource depth_,motion_,ui_,result_;
    Ptr<ID3D12DescriptorHeap> clearHeap_,sampleHeap_;
    Ptr<ID3D12RootSignature> root_;
    Ptr<ID3D12PipelineState> blit_;
    UINT w_{},h_{},mw_{},mh_{};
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
    void Init(ID3D12Device* dev,ID3D12CommandQueue* queue,UINT w,UINT h,const std::filesystem::path& directory,UINT mw,UINT mh,ID3D12Resource* const* flowSlots,UINT count) {
        if(!dev||!queue||!w||!h)throw std::runtime_error("Native Frame Warp: invalid presenter resources");
        w_=w;h_=h;mw_=mw;mh_=mh;motionSlots_=count;
        if(!mw||!mh||!count||!flowSlots)throw std::runtime_error("Frame Warp: no native flow slots");
        native_.Initialize(dev,directory);
        // Device depth is populated only from timestamp-matched AI depth; motion is decoded from the exact NvOFA pair.
        Texture(dev,depth_,mw_,mh_,DXGI_FORMAT_R32_FLOAT,D3D12_RESOURCE_FLAG_ALLOW_RENDER_TARGET,D3D12_RESOURCE_STATE_RENDER_TARGET);
        Texture(dev,motion_,mw_,mh_,DXGI_FORMAT_R16G16_FLOAT,D3D12_RESOURCE_FLAG_ALLOW_RENDER_TARGET|D3D12_RESOURCE_FLAG_ALLOW_UNORDERED_ACCESS,D3D12_RESOURCE_STATE_RENDER_TARGET);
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
            Barrier(startup.list.Get(),textures[i],D3D12_RESOURCE_STATE_RENDER_TARGET,i==0?depthRead:D3D12_RESOURCE_STATE_NON_PIXEL_SHADER_RESOURCE);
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
        dev->CreateShaderResourceView(result_.Get(),&srv,sampleHeap_->GetCPUDescriptorHandleForHeapStart());
        D3D12_DESCRIPTOR_RANGE range{};range.RangeType=D3D12_DESCRIPTOR_RANGE_TYPE_SRV;range.NumDescriptors=1;
        D3D12_ROOT_PARAMETER param{};param.ParameterType=D3D12_ROOT_PARAMETER_TYPE_DESCRIPTOR_TABLE;param.DescriptorTable={1,&range};param.ShaderVisibility=D3D12_SHADER_VISIBILITY_PIXEL;
        D3D12_ROOT_SIGNATURE_DESC rs{};rs.NumParameters=1;rs.pParameters=&param;rs.Flags=D3D12_ROOT_SIGNATURE_FLAG_ALLOW_INPUT_ASSEMBLER_INPUT_LAYOUT;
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
)SHADER";
        Check(D3DCompile(shader,sizeof(shader)-1,nullptr,nullptr,nullptr,"VS","vs_5_0",D3DCOMPILE_OPTIMIZATION_LEVEL3,0,&vs,&error),"blit VS");
        error.Reset();Check(D3DCompile(shader,sizeof(shader)-1,nullptr,nullptr,nullptr,"PS","ps_5_0",D3DCOMPILE_OPTIMIZATION_LEVEL3,0,&ps,&error),"blit PS");
        D3D12_GRAPHICS_PIPELINE_STATE_DESC p{};
        p.pRootSignature=root_.Get();p.VS={vs->GetBufferPointer(),vs->GetBufferSize()};p.PS={ps->GetBufferPointer(),ps->GetBufferSize()};
        p.SampleMask=UINT_MAX;p.RasterizerState.FillMode=D3D12_FILL_MODE_SOLID;p.RasterizerState.CullMode=D3D12_CULL_MODE_NONE;p.RasterizerState.DepthClipEnable=TRUE;
        auto& blend=p.BlendState.RenderTarget[0];blend.SrcBlend=D3D12_BLEND_ONE;blend.DestBlend=D3D12_BLEND_ZERO;blend.BlendOp=D3D12_BLEND_OP_ADD;blend.SrcBlendAlpha=D3D12_BLEND_ONE;blend.DestBlendAlpha=D3D12_BLEND_ZERO;blend.BlendOpAlpha=D3D12_BLEND_OP_ADD;blend.LogicOp=D3D12_LOGIC_OP_NOOP;blend.RenderTargetWriteMask=D3D12_COLOR_WRITE_ENABLE_ALL;
        p.DepthStencilState.DepthEnable=FALSE;p.DepthStencilState.DepthWriteMask=D3D12_DEPTH_WRITE_MASK_ZERO;p.DepthStencilState.DepthFunc=D3D12_COMPARISON_FUNC_ALWAYS;
        p.DepthStencilState.FrontFace={D3D12_STENCIL_OP_KEEP,D3D12_STENCIL_OP_KEEP,D3D12_STENCIL_OP_KEEP,D3D12_COMPARISON_FUNC_ALWAYS};p.DepthStencilState.BackFace=p.DepthStencilState.FrontFace;
        p.PrimitiveTopologyType=D3D12_PRIMITIVE_TOPOLOGY_TYPE_TRIANGLE;p.NumRenderTargets=1;p.RTVFormats[0]=DXGI_FORMAT_B8G8R8A8_UNORM;p.SampleDesc.Count=1;
        Check(dev->CreateGraphicsPipelineState(&p,IID_PPV_ARGS(&blit_)),"blit pipeline");

        depthWorker_.Init(dev,w,h,depth_.Get(),directory,true);
        D3D12_DESCRIPTOR_HEAP_DESC md{};md.Type=D3D12_DESCRIPTOR_HEAP_TYPE_CBV_SRV_UAV;md.NumDescriptors=count*2;md.Flags=D3D12_DESCRIPTOR_HEAP_FLAG_SHADER_VISIBLE;
        Check(dev->CreateDescriptorHeap(&md,IID_PPV_ARGS(&motionHeap_)),"native motion heap");
        motionStride_=dev->GetDescriptorHandleIncrementSize(md.Type);
        for(UINT i=0;i<count;++i){
            if(!flowSlots[i]||flowSlots[i]->GetDesc().Width<UINT64(mw)*mh*4)throw std::runtime_error("Frame Warp: invalid packed flow slot");
            auto cpu=motionHeap_->GetCPUDescriptorHandleForHeapStart();cpu.ptr+=SIZE_T(i)*2*motionStride_;
            D3D12_SHADER_RESOURCE_VIEW_DESC sv{};sv.Format=DXGI_FORMAT_R32_TYPELESS;sv.ViewDimension=D3D12_SRV_DIMENSION_BUFFER;
            sv.Shader4ComponentMapping=D3D12_DEFAULT_SHADER_4_COMPONENT_MAPPING;sv.Buffer.NumElements=mw*mh;sv.Buffer.Flags=D3D12_BUFFER_SRV_FLAG_RAW;
            dev->CreateShaderResourceView(flowSlots[i],&sv,cpu);cpu.ptr+=motionStride_;
            D3D12_UNORDERED_ACCESS_VIEW_DESC uv{};uv.Format=DXGI_FORMAT_R16G16_FLOAT;uv.ViewDimension=D3D12_UAV_DIMENSION_TEXTURE2D;
            dev->CreateUnorderedAccessView(motion_.Get(),nullptr,&uv,cpu);
        }
        D3D12_DESCRIPTOR_RANGE ranges[2]{};
        ranges[0].RangeType=D3D12_DESCRIPTOR_RANGE_TYPE_SRV;ranges[0].NumDescriptors=1;
        ranges[1].RangeType=D3D12_DESCRIPTOR_RANGE_TYPE_UAV;ranges[1].NumDescriptors=1;ranges[1].OffsetInDescriptorsFromTableStart=1;
        D3D12_ROOT_PARAMETER mp[2]{};mp[0].ParameterType=D3D12_ROOT_PARAMETER_TYPE_DESCRIPTOR_TABLE;mp[0].DescriptorTable={2,ranges};
        mp[1].ParameterType=D3D12_ROOT_PARAMETER_TYPE_32BIT_CONSTANTS;mp[1].Constants.Num32BitValues=2;
        D3D12_ROOT_SIGNATURE_DESC mr{};mr.NumParameters=2;mr.pParameters=mp;
        serialized.Reset();error.Reset();
        Check(D3D12SerializeRootSignature(&mr,D3D_ROOT_SIGNATURE_VERSION_1,&serialized,&error),"motion root serialize");
        Check(dev->CreateRootSignature(0,serialized->GetBufferPointer(),serialized->GetBufferSize(),IID_PPV_ARGS(&motionRoot_)),"motion root");
        static constexpr char motionShader[]=R"FLOW(
ByteAddressBuffer packed:register(t0);
RWTexture2D<float2> motion:register(u0);
cbuffer Size:register(b0){uint width;uint height;};
[numthreads(16,8,1)] void CS(uint3 id:SV_DispatchThreadID){
    if(id.x>=width||id.y>=height)return;
    uint p=packed.Load(4*(id.y*width+id.x));
    motion[id.xy]=float2(int(p<<16)>>16,int(p)>>16)*(1.0/32.0);
}
)FLOW";
        Ptr<ID3DBlob> cs;error.Reset();
        Check(D3DCompile(motionShader,sizeof(motionShader)-1,nullptr,nullptr,nullptr,"CS","cs_5_0",D3DCOMPILE_OPTIMIZATION_LEVEL3,0,&cs,&error),"native motion decode");
        D3D12_COMPUTE_PIPELINE_STATE_DESC cp{};cp.pRootSignature=motionRoot_.Get();cp.CS={cs->GetBufferPointer(),cs->GetBufferSize()};
        Check(dev->CreateComputePipelineState(&cp,IID_PPV_ARGS(&motionPSO_)),"native motion PSO");

    }
    bool Capture(ID3D12CommandQueue* q,ID3D12Fence* fence,ID3D12Resource* back,LONGLONG stamp){
        // One outstanding upload. Do not overwrite depth while a prior warp reads it.
        if(lastSubmit_&&fence->GetCompletedValue()<lastSubmit_)return false;
        return depthWorker_.Capture(q,back,stamp,D3D12_RESOURCE_STATE_PRESENT);
    }
    bool Stage(LONGLONG stamp){return depthWorker_.Stage(stamp,0)==1;}
    UINT64 Pending(UINT index,UINT64 completed) const {
        if(index>=Count)throw std::runtime_error("Native Frame Warp: invalid buffer index");
        return slots_[index].busy>completed?slots_[index].busy:0;
    }
    void Submit(ID3D12CommandQueue* queue,ID3D12Fence* fence,UINT64 done,UINT index,ID3D12Resource* back,D3D12_CPU_DESCRIPTOR_HANDLE rtv,LONGLONG timestamp,std::pair<float,float>(*sample)(LONGLONG),float aspect,float vertical,float horizontal,UINT flowSlot,ID3D12Resource* mask,LONGLONG stamp,LONGLONG previousStamp,float yawStep,float pitchStep) {
        if(!native_.Ready()||!back||!queue||!fence||index>=Count)throw std::runtime_error("Native Frame Warp: not initialized");
        if(Pending(index,fence->GetCompletedValue()))throw std::runtime_error("Native Frame Warp: allocator still in use");
        auto& slot=slots_[index];auto* list=slot.list.Get();
        Check(slot.alloc->Reset(),"frame allocator");Check(list->Reset(slot.alloc.Get(),nullptr),"frame list");
        if(flowSlot>=motionSlots_||!mask)throw std::runtime_error("Frame Warp: invalid exact flow or mask");
        // Capture() checked completion of the prior feature evaluation; it is
        // now safe to discard history after any skipped real frame.
        if(registeredStamp_!=previousStamp||!registeredStamp_){native_.ResetHistory();yaw_=pitch_=0;}
        const float previousYaw=yaw_,previousPitch=pitch_;
        yaw_=std::remainder(yaw_+yawStep,6.28318530718f);
        pitch_=std::clamp(pitch_+pitchStep,-1.553343f,1.553343f);
        depthWorker_.Record(list,depth_.Get());
        Barrier(list,motion_.Get(),D3D12_RESOURCE_STATE_NON_PIXEL_SHADER_RESOURCE,D3D12_RESOURCE_STATE_UNORDERED_ACCESS);
        ID3D12DescriptorHeap* mh[]={motionHeap_.Get()};list->SetDescriptorHeaps(1,mh);
        list->SetPipelineState(motionPSO_.Get());list->SetComputeRootSignature(motionRoot_.Get());
        auto gpu=motionHeap_->GetGPUDescriptorHandleForHeapStart();gpu.ptr+=UINT64(flowSlot)*2*motionStride_;
        list->SetComputeRootDescriptorTable(0,gpu);const UINT extent[]={mw_,mh_};
        list->SetComputeRoot32BitConstants(1,2,extent,0);list->Dispatch((mw_+15)/16,(mh_+7)/8,1);
        Barrier(list,motion_.Get(),D3D12_RESOURCE_STATE_UNORDERED_ACCESS,D3D12_RESOURCE_STATE_NON_PIXEL_SHADER_RESOURCE);
        Barrier(list,back,D3D12_RESOURCE_STATE_PRESENT,D3D12_RESOURCE_STATE_NON_PIXEL_SHADER_RESOURCE);
        PreFgWarp::Frame input{};
        input.color=back;input.transparentUi=ui_.Get();input.depth=depth_.Get();input.motion=motion_.Get();input.output=result_.Get();
        input.colorWidth=w_;input.colorHeight=h_;input.motionWidth=mw_;input.motionHeight=mh_;
        input.captureTimestampQpc=timestamp;input.sampleLatestCamera=sample;input.verticalFovDegrees=vertical;input.horizontalFovDegrees=horizontal;input.gameAspectRatio=aspect;
        input.fixedOutputExtent=true;input.collectMouseTiming=false;input.skipIdentityEvaluation=true;
        input.noWarpMask=mask;input.absolutePose=true;
        input.sourceYaw=yaw_;input.sourcePitch=pitch_;input.previousYaw=previousYaw;input.previousPitch=previousPitch;
        Barrier(list,mask,D3D12_RESOURCE_STATE_PIXEL_SHADER_RESOURCE,D3D12_RESOURCE_STATE_NON_PIXEL_SHADER_RESOURCE);
        const auto actual=native_.WarpRealFrame(list,input);
        Barrier(list,mask,D3D12_RESOURCE_STATE_NON_PIXEL_SHADER_RESOURCE,D3D12_RESOURCE_STATE_PIXEL_SHADER_RESOURCE);
        if(actual.yawRadians!=0.0f||actual.pitchRadians!=0.0f) {
            Barrier(list,result_.Get(),D3D12_RESOURCE_STATE_UNORDERED_ACCESS,D3D12_RESOURCE_STATE_PIXEL_SHADER_RESOURCE);
            Barrier(list,back,D3D12_RESOURCE_STATE_NON_PIXEL_SHADER_RESOURCE,D3D12_RESOURCE_STATE_RENDER_TARGET);
            list->SetGraphicsRootSignature(root_.Get());list->SetPipelineState(blit_.Get());
            ID3D12DescriptorHeap* heaps[]={sampleHeap_.Get()};list->SetDescriptorHeaps(1,heaps);list->SetGraphicsRootDescriptorTable(0,sampleHeap_->GetGPUDescriptorHandleForHeapStart());
            const D3D12_VIEWPORT vp{0,0,float(w_),float(h_),0,1};const D3D12_RECT rect{0,0,LONG(w_),LONG(h_)};
            list->RSSetViewports(1,&vp);list->RSSetScissorRects(1,&rect);list->OMSetRenderTargets(1,&rtv,FALSE,nullptr);list->IASetPrimitiveTopology(D3D_PRIMITIVE_TOPOLOGY_TRIANGLELIST);list->DrawInstanced(3,1,0,0);
            Barrier(list,back,D3D12_RESOURCE_STATE_RENDER_TARGET,D3D12_RESOURCE_STATE_PRESENT);
            Barrier(list,result_.Get(),D3D12_RESOURCE_STATE_PIXEL_SHADER_RESOURCE,D3D12_RESOURCE_STATE_UNORDERED_ACCESS);
        }else{
            Barrier(list,back,D3D12_RESOURCE_STATE_NON_PIXEL_SHADER_RESOURCE,D3D12_RESOURCE_STATE_PRESENT);
        }
        Check(list->Close(),"frame close");ID3D12CommandList* submitted[]={list};queue->ExecuteCommandLists(1,submitted);
        Check(queue->Signal(fence,done),"frame fence");slot.busy=done;lastSubmit_=done;registeredStamp_=stamp;
    }
    void Shutdown() {depthWorker_.Shutdown();native_.Shutdown();}
};
