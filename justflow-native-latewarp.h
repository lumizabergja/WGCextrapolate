#pragma once
// NVIDIA LateWarp registration/evaluation sequence adapted from JustFlow
// (c) 2026 wealdly, MIT. See JUSTFLOW-LICENSE.txt.
// All textures and dispatches are owned by our presenter, never the game.
#include "dlss_bridge.h"
#include "nvsdk_ngx.h"
#include <filesystem>
#include <cmath>
#include <cstring>
#include <cstdio>
#include <stdexcept>
#include <vector>

class JfNativeLatewarp {
    ComPtr<ID3D12Device> dev_;
    ComPtr<ID3D12CommandQueue> queue_;
    ComPtr<ID3D12Resource> depth_, motion_, ui_, output_;
    NVSDK_NGX_Parameter* params_{};
    NVSDK_NGX_Handle* feature_{};
    NVSDK_NGX_FeatureCommonInfo common_{};
    std::wstring path_;
    const wchar_t* paths_[1]{};
    UINT w_{},h_{},dw_{},dh_{};
    unsigned long long frameId_{};
    float proj_[16]{},source_[16]{},target_[16]{};
    static constexpr auto Read=D3D12_RESOURCE_STATE_NON_PIXEL_SHADER_RESOURCE;
    static void Check(NVSDK_NGX_Result r,const char* where) {
        if(NVSDK_NGX_FAILED(r)) {
            char b[128]{};snprintf(b,sizeof(b),"LateWarp %s NGX 0x%08X",where,static_cast<unsigned>(r));
            throw std::runtime_error(b);
        }
    }
    static NVSDK_NGX_Result SafeEval(ID3D12GraphicsCommandList* l,NVSDK_NGX_Handle* f,NVSDK_NGX_Parameter* p,DWORD* fault) {
        NVSDK_NGX_Result r=(NVSDK_NGX_Result)0x7fffffff;
        __try {r=NVSDK_NGX_D3D12_EvaluateFeature(l,f,p,nullptr);}
        __except(EXCEPTION_EXECUTE_HANDLER){*fault=GetExceptionCode();}
        return r;
    }
    static void Barrier(ID3D12GraphicsCommandList* l,ID3D12Resource* r,D3D12_RESOURCE_STATES from,D3D12_RESOURCE_STATES to){
        D3D12_RESOURCE_BARRIER b{};b.Type=D3D12_RESOURCE_BARRIER_TYPE_TRANSITION;
        b.Transition={r,D3D12_RESOURCE_BARRIER_ALL_SUBRESOURCES,from,to};l->ResourceBarrier(1,&b);
    }
    static void Uav(ID3D12GraphicsCommandList* l,ID3D12Resource* r){
        D3D12_RESOURCE_BARRIER b{};b.Type=D3D12_RESOURCE_BARRIER_TYPE_UAV;b.UAV.pResource=r;l->ResourceBarrier(1,&b);
    }
    ComPtr<ID3D12Resource> Texture(UINT w,UINT h,DXGI_FORMAT fmt,D3D12_RESOURCE_FLAGS flags,D3D12_RESOURCE_STATES state){
        D3D12_HEAP_PROPERTIES hp{};hp.Type=D3D12_HEAP_TYPE_DEFAULT;hp.CreationNodeMask=hp.VisibleNodeMask=1;
        D3D12_RESOURCE_DESC d{};d.Dimension=D3D12_RESOURCE_DIMENSION_TEXTURE2D;d.Width=w;d.Height=h;d.DepthOrArraySize=d.MipLevels=1;
        d.Format=fmt;d.SampleDesc.Count=1;d.Flags=flags;
        ComPtr<ID3D12Resource> r;HR(dev_->CreateCommittedResource(&hp,D3D12_HEAP_FLAG_NONE,&d,state,nullptr,IID_PPV_ARGS(&r)),"LateWarp texture");
        return r;
    }
    ComPtr<ID3D12Resource> Upload(ID3D12GraphicsCommandList* l,ID3D12Resource* tex,uint32_t value){
        auto d=tex->GetDesc();D3D12_PLACED_SUBRESOURCE_FOOTPRINT f{};UINT rows{};UINT64 rowBytes{},bytes{};
        dev_->GetCopyableFootprints(&d,0,1,0,&f,&rows,&rowBytes,&bytes);
        D3D12_HEAP_PROPERTIES hp{};hp.Type=D3D12_HEAP_TYPE_UPLOAD;hp.CreationNodeMask=hp.VisibleNodeMask=1;
        D3D12_RESOURCE_DESC bd{};bd.Dimension=D3D12_RESOURCE_DIMENSION_BUFFER;bd.Width=bytes;bd.Height=1;
        bd.DepthOrArraySize=bd.MipLevels=1;bd.SampleDesc.Count=1;bd.Layout=D3D12_TEXTURE_LAYOUT_ROW_MAJOR;
        ComPtr<ID3D12Resource> up;HR(dev_->CreateCommittedResource(&hp,D3D12_HEAP_FLAG_NONE,&bd,D3D12_RESOURCE_STATE_GENERIC_READ,nullptr,IID_PPV_ARGS(&up)),"LateWarp upload");
        void* p{};D3D12_RANGE noRead{0,0};HR(up->Map(0,&noRead,&p),"LateWarp upload map");
        for(UINT y=0;y<rows;++y){auto* row=reinterpret_cast<uint32_t*>(static_cast<unsigned char*>(p)+f.Offset+UINT64(y)*f.Footprint.RowPitch);for(UINT x=0;x<d.Width;++x)row[x]=value;}
        up->Unmap(0,nullptr);
        D3D12_TEXTURE_COPY_LOCATION src{};src.pResource=up.Get();src.Type=D3D12_TEXTURE_COPY_TYPE_PLACED_FOOTPRINT;src.PlacedFootprint=f;
        D3D12_TEXTURE_COPY_LOCATION dst{};dst.pResource=tex;dst.Type=D3D12_TEXTURE_COPY_TYPE_SUBRESOURCE_INDEX;
        l->CopyTextureRegion(&dst,0,0,0,&src,nullptr);Barrier(l,tex,D3D12_RESOURCE_STATE_COPY_DEST,Read);return up;
    }
    void Drain(){
        if(!queue_||!dev_)return;
        ComPtr<ID3D12Fence> f;HR(dev_->CreateFence(0,D3D12_FENCE_FLAG_NONE,IID_PPV_ARGS(&f)),"LateWarp drain fence");
        HR(queue_->Signal(f.Get(),1),"LateWarp drain signal");
        if(f->GetCompletedValue()<1){HANDLE ev=CreateEventW(nullptr,FALSE,FALSE,nullptr);if(!ev)throw std::runtime_error("LateWarp drain event");
            HRESULT hr=f->SetEventOnCompletion(1,ev);DWORD res=SUCCEEDED(hr)?WaitForSingleObject(ev,5000):WAIT_FAILED;CloseHandle(ev);
            if(res!=WAIT_OBJECT_0)throw std::runtime_error("LateWarp queue drain failed");}
    }
    void Rect(const char* key,UINT w,UINT h){
        const std::string k=key;params_->Set((k+".Subrect.Base.X").c_str(),0u);params_->Set((k+".Subrect.Base.Y").c_str(),0u);
        params_->Set((k+".Subrect.Width").c_str(),w);params_->Set((k+".Subrect.Height").c_str(),h);
    }
    static void View(float* m,float yaw,float pitch){
        const float cy=cosf(yaw),sy=sinf(yaw),cp=cosf(pitch),sp=sinf(pitch);
        const float v[16]={cy,sy*sp,sy*cp,0, 0,cp,-sp,0, -sy,cy*sp,cy*cp,0, 0,0,0,1};
        memcpy(m,v,sizeof(v));
    }
public:
    ~JfNativeLatewarp(){Shutdown();}
    void Init(ID3D12Device* dev,ID3D12CommandQueue* queue,UINT w,UINT h,UINT dw,UINT dh){
        dev_=dev;queue_=queue;w_=w;h_=h;dw_=dw;dh_=dh;
        wchar_t exe[MAX_PATH]{};GetModuleFileNameW(nullptr,exe,MAX_PATH);
        path_=std::filesystem::path(exe).parent_path().wstring();
        if(!std::filesystem::exists(std::filesystem::path(path_)/L"nvngx_latewarp.dll"))
            throw std::runtime_error("LateWarp runtime missing: nvngx_latewarp.dll beside FG.exe. Disable LateWarp or install the runtime.");
        paths_[0]=path_.c_str();common_.PathListInfo.Path=paths_;common_.PathListInfo.Length=1;
        common_.LoggingInfo.MinimumLoggingLevel=NVSDK_NGX_LOGGING_LEVEL_OFF;
        Check(NVSDK_NGX_D3D12_Init(0x1000000ULL,path_.c_str(),dev,&common_,NVSDK_NGX_Version_API),"Init");
        Check(NVSDK_NGX_D3D12_AllocateParameters(&params_),"AllocateParameters");
        if(!params_)throw std::runtime_error("LateWarp NGX parameter block unavailable");
        depth_=Texture(dw,dh,DXGI_FORMAT_R32_FLOAT,D3D12_RESOURCE_FLAG_NONE,D3D12_RESOURCE_STATE_COPY_DEST);
        motion_=Texture(dw,dh,DXGI_FORMAT_R16G16_FLOAT,D3D12_RESOURCE_FLAG_NONE,D3D12_RESOURCE_STATE_COPY_DEST);
        ui_=Texture(w,h,DXGI_FORMAT_R8G8B8A8_UNORM,D3D12_RESOURCE_FLAG_NONE,D3D12_RESOURCE_STATE_COPY_DEST);
        output_=Texture(w,h,DXGI_FORMAT_R8G8B8A8_UNORM,D3D12_RESOURCE_FLAG_ALLOW_UNORDERED_ACCESS,D3D12_RESOURCE_STATE_UNORDERED_ACCESS);
        ComPtr<ID3D12CommandAllocator> a;ComPtr<ID3D12GraphicsCommandList> l;
        HR(dev->CreateCommandAllocator(D3D12_COMMAND_LIST_TYPE_DIRECT,IID_PPV_ARGS(&a)),"LateWarp init allocator");
        HR(dev->CreateCommandList(0,D3D12_COMMAND_LIST_TYPE_DIRECT,a.Get(),nullptr,IID_PPV_ARGS(&l)),"LateWarp init list");
        float farDepth=.9995f;uint32_t bits{};memcpy(&bits,&farDepth,4);
        auto a0=Upload(l.Get(),depth_.Get(),bits),a1=Upload(l.Get(),motion_.Get(),0),a2=Upload(l.Get(),ui_.Get(),0);
        params_->Set("Latewarp.Output.Width",w);params_->Set("Latewarp.Output.Height",h);
        const auto result=NVSDK_NGX_D3D12_CreateFeature(l.Get(),NVSDK_NGX_Feature_Reserved15,params_,&feature_);
        HR(l->Close(),"LateWarp init close");ID3D12CommandList* lists[]={l.Get()};queue->ExecuteCommandLists(1,lists);Drain();
        Check(result,"CreateFeature");if(!feature_)throw std::runtime_error("LateWarp CreateFeature returned null");
    }
    ID3D12Resource* Output()const{return output_.Get();}
    // Each new image, real or synthetic, is a new anchor for NGX. This does not
    // promote synthetic pixels into the OFA/game history. Register then warp.
    void Evaluate(ID3D12GraphicsCommandList* l,ID3D12Resource* color,ID3D12Resource* mask,float yaw,float pitch,float tx,float ty){
        const float f=1.f/std::max(ty,.001f),q=1000.f/999.9f;
        const float projection[16]={1.f/std::max(tx,.001f),0,0,0,0,f,0,0,0,0,q,1,0,0,-.1f*q,0};
        memcpy(proj_,projection,sizeof(projection));View(source_,0,0);View(target_,yaw,pitch);
        auto* p=params_;
        p->Set("Latewarp.Backbuffer",color);p->Set("Latewarp.HudlessColor",color);
        p->Set("Latewarp.UIColorAlpha",ui_.Get());p->Set("Depth",depth_.Get());p->Set("MotionVectors",motion_.Get());
        p->Set("Output",output_.Get());p->Set("Latewarp.NoWarpMask",mask);
        Rect("Latewarp.Backbuffer",w_,h_);Rect("Latewarp.HudlessColor",w_,h_);Rect("Latewarp.UIColorAlpha",w_,h_);
        Rect("Latewarp.Output",w_,h_);Rect("Latewarp.Depth",dw_,dh_);Rect("Latewarp.MV",dw_,dh_);Rect("Latewarp.NoWarpMask",w_,h_);
        p->Set("Latewarp.WorldToViewMatrix",static_cast<void*>(target_));p->Set("Latewarp.ViewToClipMatrix",static_cast<void*>(proj_));
        p->Set("Latewarp.PrevRenderedWorldToViewMatrix",static_cast<void*>(source_));p->Set("Latewarp.PrevRenderedViewToClipMatrix",static_cast<void*>(proj_));
        p->Set("Latewarp.DepthInverted",0u);p->Set("Latewarp.EvalFlags",0u);p->Set("Latewarp.UsePremultiplyUIAlpha",0u);
        DWORD fault=0;auto eval=[&](unsigned rendered){p->Set("Latewarp.IsRenderedFrame",rendered);p->Set("Latewarp.FrameID",++frameId_);
            auto r=SafeEval(l,feature_,p,&fault);if(fault){char msg[100]{};snprintf(msg,sizeof(msg),"LateWarp native evaluation exception 0x%08lX",fault);throw std::runtime_error(msg);}Check(r,rendered?"register":"warp");};
        eval(1);Uav(l,output_.Get());eval(0);Uav(l,output_.Get());
    }
    void Shutdown()noexcept{
        if(queue_){try{Drain();}catch(...){}}
        if(feature_)NVSDK_NGX_D3D12_ReleaseFeature(feature_);
        if(params_)NVSDK_NGX_D3D12_DestroyParameters(params_);
        feature_=nullptr;params_=nullptr;
        // NGX core may be shared with the existing presenter Reflex module.
        output_.Reset();ui_.Reset();motion_.Reset();depth_.Reset();queue_.Reset();dev_.Reset();
    }
};
