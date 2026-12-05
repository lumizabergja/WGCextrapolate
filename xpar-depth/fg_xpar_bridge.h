#pragma once
// Experimental external XPAR producer. No in-game add-on, no injection.
// Upstream protocol.hpp is fetched at the exact audited GPL-3.0 revision.
#include "xpar_protocol.hpp"
#include <d3d12.h>
#include <dxgi1_6.h>
#include <wrl/client.h>
#include <filesystem>
#include <vector>
#include <cmath>
#include <cstring>
#include <stdexcept>
#include <algorithm>
#include <cstdint>

namespace fg_xpar {
using Microsoft::WRL::ComPtr;
inline void check(HRESULT hr,const char* msg){if(FAILED(hr))throw std::runtime_error(std::string(msg)+" HRESULT "+std::to_string(static_cast<unsigned>(hr)));}
inline std::wstring env(const wchar_t* key) {
    DWORD n=GetEnvironmentVariableW(key,nullptr,0);
    if(!n)return {};
    std::wstring v(n,L'\0'); DWORD k=GetEnvironmentVariableW(key,v.data(),n);
    if(!k||k>=n)throw std::runtime_error("XPAR environment read failed");
    v.resize(k);return v;
}
inline bool enabled(){return env(L"FG_XPAR_ENABLE")==L"1";}
inline std::wstring quote(const std::wstring& s){
    if(s.find(L'"')!=std::wstring::npos||s.empty())throw std::runtime_error("XPAR invalid command path");
    return L"\""+s+L"\"";
}
struct Handle {
    HANDLE h{};
    Handle()=default;
    Handle(const Handle&)=delete;Handle& operator=(const Handle&)=delete;
    ~Handle(){if(h)CloseHandle(h);}
    void set(HANDLE p){if(h)CloseHandle(h);h=p;if(!h)throw std::runtime_error("XPAR Win32 handle creation failed");}
};
struct Child {
    Handle process;
    void start(const std::wstring& exe,std::wstring args){
        if(!std::filesystem::is_regular_file(exe))throw std::runtime_error("XPAR executable path missing");
        STARTUPINFOW si{};si.cb=sizeof(si);PROCESS_INFORMATION pi{};
        std::wstring cmd=quote(exe)+L" "+args;
        if(!CreateProcessW(exe.c_str(),cmd.data(),nullptr,nullptr,FALSE,CREATE_NO_WINDOW,nullptr,
             std::filesystem::path(exe).parent_path().c_str(),&si,&pi))throw std::runtime_error("XPAR child launch failed");
        CloseHandle(pi.hThread);process.set(pi.hProcess);
    }
    bool alive()const{return process.h&&WaitForSingleObject(process.h,0)==WAIT_TIMEOUT;}
    void stop(){if(alive()){TerminateProcess(process.h,0);WaitForSingleObject(process.h,2000);}}
    ~Child(){stop();}
};
struct DepthHeader {std::uint32_t w,h,dw,dh,status,stop;std::uint32_t reserved[10];};
static_assert(sizeof(DepthHeader)==64);
class Bridge {
    ID3D12Device* dev_;
    UINT w_,h_,dw_,dh_,pitch_,dpitch_;
    DWORD pid_=GetCurrentProcessId();
    fw::Shared* sh_{};
    DepthHeader* work_{};
    Handle mapping_,workMap_,request_,complete_,gpuEvent_,fenceHandle_;
    Child python_,presenter_;
    ComPtr<ID3D12CommandQueue> queue_;
    ComPtr<ID3D12CommandAllocator> alloc_;
    ComPtr<ID3D12GraphicsCommandList> list_;
    ComPtr<ID3D12Fence> fence_;
    ComPtr<ID3D12Resource> readback_,upload_;
    struct Slot{ComPtr<ID3D12Resource> color,depth;Handle colorHandle,depthHandle;};
    Slot slots_[fw::kSlots];
    UINT64 serial_{},seq_{};
    int writing_=-1;
    LONGLONG stamp_{};
    size_t colorBytes()const{return size_t(w_)*h_*4;}
    size_t depthBytes()const{return size_t(dw_)*dh_*4;}
    std::uint8_t* pixels(){return reinterpret_cast<std::uint8_t*>(work_)+sizeof(DepthHeader);}
    std::uint8_t* depths(){return pixels()+colorBytes();}
    void readyList(){
        check(alloc_->Reset(),"XPAR allocator reset");
        check(list_->Reset(alloc_.Get(),nullptr),"XPAR list reset");
    }
    void submit(){
        check(list_->Close(),"XPAR list close");
        ID3D12CommandList* cmd[]={list_.Get()};
        queue_->ExecuteCommandLists(1,cmd);
        check(queue_->Signal(fence_.Get(),++serial_),"XPAR signal");
    }
    void waitGpu(){
        if(fence_->GetCompletedValue()==UINT64_MAX)throw std::runtime_error("XPAR device removed");
        if(fence_->GetCompletedValue()<serial_){
            check(fence_->SetEventOnCompletion(serial_,gpuEvent_.h),"XPAR fence event");
            if(WaitForSingleObject(gpuEvent_.h,5000)!=WAIT_OBJECT_0)
                throw std::runtime_error("XPAR GPU transfer timed out");
        }
    }
    void buffer(ComPtr<ID3D12Resource>& out,UINT64 size,D3D12_HEAP_TYPE type,D3D12_RESOURCE_STATES state){
        D3D12_HEAP_PROPERTIES hp{};hp.Type=type;hp.CreationNodeMask=hp.VisibleNodeMask=1;
        D3D12_RESOURCE_DESC d{};d.Dimension=D3D12_RESOURCE_DIMENSION_BUFFER;d.Width=size;d.Height=1;d.DepthOrArraySize=1;d.MipLevels=1;d.SampleDesc.Count=1;d.Layout=D3D12_TEXTURE_LAYOUT_ROW_MAJOR;
        check(dev_->CreateCommittedResource(&hp,D3D12_HEAP_FLAG_NONE,&d,state,nullptr,IID_PPV_ARGS(&out)),"XPAR transfer buffer");
    }
    void texture(ComPtr<ID3D12Resource>& out,Handle& handle,UINT w,UINT h,DXGI_FORMAT fmt,int slot,int kind){
        D3D12_HEAP_PROPERTIES hp{};hp.Type=D3D12_HEAP_TYPE_DEFAULT;hp.CreationNodeMask=hp.VisibleNodeMask=1;
        D3D12_RESOURCE_DESC d{};d.Dimension=D3D12_RESOURCE_DIMENSION_TEXTURE2D;d.Width=w;d.Height=h;d.DepthOrArraySize=1;d.MipLevels=1;d.Format=fmt;d.SampleDesc.Count=1;d.Layout=D3D12_TEXTURE_LAYOUT_UNKNOWN;d.Flags=D3D12_RESOURCE_FLAG_ALLOW_SIMULTANEOUS_ACCESS;
        check(dev_->CreateCommittedResource(&hp,D3D12_HEAP_FLAG_SHARED,&d,D3D12_RESOURCE_STATE_COMMON,nullptr,IID_PPV_ARGS(&out)),"XPAR shared texture");
        auto name=fw::object_name(pid_,sh_->session,L"tex",slot,kind,1);
        HANDLE raw{};check(dev_->CreateSharedHandle(out.Get(),nullptr,GENERIC_ALL,name.c_str(),&raw),"XPAR named texture");handle.set(raw);
    }
    void copyTexture(ID3D12Resource* dst,ID3D12Resource* src,UINT w,UINT h,UINT pitch,DXGI_FORMAT fmt){
        D3D12_TEXTURE_COPY_LOCATION d{};d.pResource=dst;d.Type=D3D12_TEXTURE_COPY_TYPE_SUBRESOURCE_INDEX;
        D3D12_TEXTURE_COPY_LOCATION s{};s.pResource=src;s.Type=D3D12_TEXTURE_COPY_TYPE_PLACED_FOOTPRINT;
        s.PlacedFootprint.Footprint={fmt,w,h,1,pitch};
        list_->CopyTextureRegion(&d,0,0,0,&s,nullptr);
    }
    fw::Camera camera(bool reset){
        fw::Camera c{};
        // Seed matches CameraEstimator's infinite reversed-Z convention;
        // estimated=1 asks upstream to derive actual motion from pictures.
        const float aspect=float(w_)/h_, vfov=1.05f,sy=1.0f/std::tan(vfov*.5f),sx=sy/aspect;
        const float p[16]={sx,0,0,0,0,sy,0,0,0,0,0,1,0,0,1,0};
        const float inv[16]={1/sx,0,0,0,0,1/sy,0,0,0,0,0,1,0,0,1,0};
        std::memcpy(c.view_to_clip,p,sizeof p);std::memcpy(c.clip_to_view,inv,sizeof inv);
        for(int i=0;i<4;++i)c.clip_to_prev_clip[5*i]=1;
        c.right[0]=c.up[1]=c.fwd[2]=1;c.near_plane=1;c.fov=vfov;c.aspect=aspect;c.depth_inverted=1;
        c.mvec_scale[0]=c.mvec_scale[1]=1;c.estimated=1;c.valid=1;c.reset=reset?1u:0u;c.position_epoch=1;
        return c;
    }
    void settings(){
        auto& s=sh_->settings;
        s.enabled=1;s.use_mouse=1;s.warp_engine=1;s.rotation_extrapolation=1;s.max_horizon_ms=50;
        s.present_lead_auto=1;s.prediction_ms=0;s.auto_prediction=6;
        s.no_warp_mask=1;s.keep_attached=1;s.near_camera_rule=1;s.hold_characters=1;s.follow_share=1;s.share_from_input=1;
        s.edge_fill=2;s.memory_resolution=2;s.whole_pixels=1;s.even_pacing=1;s.ui_scale=1;s.fps_counter=0;
        // Do not enable interpolation, ReShade effects, game hooks, or game frame cap.
        s.object_interp=0;s.reshade_on_output=0;s.frame_cap=0;s.background_memory=0;
    }
public:
    Bridge(ID3D12Device* dev,HWND target,UINT w,UINT h,UINT pitch):dev_(dev),w_(w),h_(h),pitch_(pitch){
        static_assert(fw::kVersion==95);
        if(!dev||!IsWindow(target)||!w||!h||w>8192||h>8192||pitch<w*4||pitch%256)
            throw std::runtime_error("XPAR unsupported raw capture layout");
        double scale=196.0/std::min(w,h);
        dw_=UINT(std::max(1.0,std::round(w*scale/14.0)))*14;
        dh_=UINT(std::max(1.0,std::round(h*scale/14.0)))*14;dpitch_=(dw_*4+255)&~255u;
        auto model=env(L"FG_XPAR_MODEL"),script=env(L"FG_XPAR_WORKER"),py=env(L"FG_XPAR_PYTHON"),xpar=env(L"FG_XPAR_PRESENTER");
        if(!std::filesystem::is_regular_file(model)||!std::filesystem::is_regular_file(script))
            throw std::runtime_error("XPAR model/worker missing");
        mapping_.set(CreateFileMappingW(INVALID_HANDLE_VALUE,nullptr,PAGE_READWRITE,0,DWORD(sizeof(fw::Shared)),fw::map_name(pid_).c_str()));
        if(GetLastError()==ERROR_ALREADY_EXISTS)throw std::runtime_error("XPAR mapping already exists");
        sh_=static_cast<fw::Shared*>(MapViewOfFile(mapping_.h,FILE_MAP_ALL_ACCESS,0,0,sizeof(fw::Shared)));
        if(!sh_)throw std::runtime_error("XPAR map view failed");
        std::memset(sh_,0,sizeof(*sh_));sh_->magic=fw::kMagic;sh_->version=fw::kVersion;sh_->producer_pid=pid_;sh_->session=UINT64(fw::qpc_now());
        sh_->adapter=dev_->GetAdapterLuid();sh_->game_hwnd=reinterpret_cast<UINT64>(target);sh_->backbuffer_format=DXGI_FORMAT_B8G8R8A8_UNORM;
        sh_->color_space=DXGI_COLOR_SPACE_RGB_FULL_G22_NONE_P709;sh_->backbuffer_width=w_;sh_->backbuffer_height=h_;
        LARGE_INTEGER q{};QueryPerformanceFrequency(&q);sh_->qpc_frequency=q.QuadPart;
        settings();
        D3D12_COMMAND_QUEUE_DESC desc{};desc.Type=D3D12_COMMAND_LIST_TYPE_DIRECT;
        check(dev_->CreateCommandQueue(&desc,IID_PPV_ARGS(&queue_)),"XPAR copy queue");
        check(dev_->CreateCommandAllocator(desc.Type,IID_PPV_ARGS(&alloc_)),"XPAR allocator");
        check(dev_->CreateCommandList(0,desc.Type,alloc_.Get(),nullptr,IID_PPV_ARGS(&list_)),"XPAR list");
        check(list_->Close(),"XPAR initial close");
        check(dev_->CreateFence(0,D3D12_FENCE_FLAG_SHARED,IID_PPV_ARGS(&fence_)),"XPAR shared fence");
        HANDLE raw{};auto name=fw::object_name(pid_,sh_->session,L"fence");
        check(dev_->CreateSharedHandle(fence_.Get(),nullptr,GENERIC_ALL,name.c_str(),&raw),"XPAR named fence");fenceHandle_.set(raw);
        gpuEvent_.set(CreateEventW(nullptr,FALSE,FALSE,nullptr));
        buffer(readback_,UINT64(pitch_)*h_,D3D12_HEAP_TYPE_READBACK,D3D12_RESOURCE_STATE_COPY_DEST);
        buffer(upload_,UINT64(dpitch_)*dh_,D3D12_HEAP_TYPE_UPLOAD,D3D12_RESOURCE_STATE_GENERIC_READ);
        for(int i=0;i<fw::kSlots;++i){
            texture(slots_[i].color,slots_[i].colorHandle,w_,h_,DXGI_FORMAT_B8G8R8A8_UNORM,i,fw::kBackbuffer);
            texture(slots_[i].depth,slots_[i].depthHandle,dw_,dh_,DXGI_FORMAT_R32_FLOAT,i,fw::kDepth);
        }
        std::wstring base=L"Local\\FG_XPAR_Depth_"+std::to_wstring(pid_)+L"_"+std::to_wstring(sh_->session);
        const size_t bytes=sizeof(DepthHeader)+colorBytes()+depthBytes();
        workMap_.set(CreateFileMappingW(INVALID_HANDLE_VALUE,nullptr,PAGE_READWRITE,0,DWORD(bytes),base.c_str()));
        work_=static_cast<DepthHeader*>(MapViewOfFile(workMap_.h,FILE_MAP_ALL_ACCESS,0,0,bytes));
        if(!work_)throw std::runtime_error("XPAR depth map view failed");
        *work_=DepthHeader{};work_->w=w_;work_->h=h_;work_->dw=dw_;work_->dh=dh_;
        request_.set(CreateEventW(nullptr,FALSE,FALSE,(base+L"_request").c_str()));
        complete_.set(CreateEventW(nullptr,FALSE,FALSE,(base+L"_complete").c_str()));
        python_.start(py,quote(script)+L" --map "+quote(base)+L" --model "+quote(model)+L" --width "+std::to_wstring(w_)+L" --height "+std::to_wstring(h_)+L" --depth-width "+std::to_wstring(dw_)+L" --depth-height "+std::to_wstring(dh_));
        presenter_.start(xpar,L"--pid "+std::to_wstring(pid_));
    }
    ~Bridge(){
        if(work_){work_->stop=1;if(request_.h)SetEvent(request_.h);}
        if(sh_)sh_->settings.enabled=0;
        presenter_.stop();python_.stop();
        if(work_)UnmapViewOfFile(work_);if(sh_)UnmapViewOfFile(sh_);
    }
    bool pending()const{return writing_>=0;}
    void poll(){
        if(!python_.alive()||!presenter_.alive())throw std::runtime_error("XPAR presenter or depth worker exited");
        if(!pending()||WaitForSingleObject(complete_.h,0)!=WAIT_OBJECT_0)return;
        if(work_->status!=1)throw std::runtime_error("XPAR depth inference failed; check worker error file");
        auto& slot=slots_[writing_];auto& m=sh_->slots[writing_];
        const float* z=reinterpret_cast<const float*>(depths());
        for(size_t i=0;i<size_t(dw_)*dh_;++i)if(!std::isfinite(z[i])||z[i]<=0||z[i]>1)
            throw std::runtime_error("XPAR invalid estimated depth");
        void* p{};D3D12_RANGE empty{0,0};check(upload_->Map(0,&empty,&p),"XPAR depth upload map");
        for(UINT y=0;y<dh_;++y)std::memcpy(static_cast<std::uint8_t*>(p)+size_t(y)*dpitch_,depths()+size_t(y)*dw_*4,size_t(dw_)*4);
        D3D12_RANGE written{0,SIZE_T(dpitch_)*dh_};upload_->Unmap(0,&written);
        readyList();copyTexture(slot.depth.Get(),upload_.Get(),dw_,dh_,dpitch_,DXGI_FORMAT_R32_FLOAT);submit();waitGpu();
        m.frame_id=++seq_;m.fence_value=serial_;m.qpc_present=m.qpc_constants=stamp_;m.qpc_sim_start=0;m.camera=camera(seq_==1);
        m.tex[fw::kBackbuffer]={w_,h_,DXGI_FORMAT_B8G8R8A8_UNORM,1,0,0,w_,h_,1,0};
        m.tex[fw::kDepth]={dw_,dh_,DXGI_FORMAT_R32_FLOAT,1,0,0,dw_,dh_,1,0};
        InterlockedExchange(&m.state,fw::kReady);InterlockedExchange64(&sh_->latest_ready_frame,static_cast<LONG64>(seq_));
        InterlockedIncrement(&sh_->frames_total);InterlockedIncrement(&sh_->presents_total);
        writing_=-1;
    }
    // Called only after the FG capture consumer claims the mailbox. Returns
    // after RAW reads finish; the mailbox can be released immediately.
    bool capture(ID3D12Resource* raw,ID3D12Fence* sourceFence,UINT64 ready,LONGLONG stamp){
        if(pending())return false;
        int i=-1;
        for(int k=0;k<fw::kSlots;++k)
            if(InterlockedCompareExchange(&sh_->slots[k].state,fw::kWriting,fw::kFree)==fw::kFree){i=k;break;}
        if(i<0)return false;
        if(!raw||!sourceFence||raw->GetDesc().Width<UINT64(pitch_)*h_)throw std::runtime_error("XPAR raw extent invalid");
        writing_=i;stamp_=stamp;
        auto& meta=sh_->slots[i];std::memset(reinterpret_cast<char*>(&meta)+sizeof(LONG),0,sizeof(meta)-sizeof(LONG));
        check(queue_->Wait(sourceFence,ready),"XPAR RAW capture dependency");
        readyList();copyTexture(slots_[i].color.Get(),raw,w_,h_,pitch_,DXGI_FORMAT_B8G8R8A8_UNORM);
        list_->CopyBufferRegion(readback_.Get(),0,raw,0,UINT64(pitch_)*h_);submit();waitGpu();
        void* p{};D3D12_RANGE read{0,SIZE_T(pitch_)*h_};check(readback_->Map(0,&read,&p),"XPAR readback map");
        for(UINT y=0;y<h_;++y)std::memcpy(pixels()+size_t(y)*w_*4,static_cast<const std::uint8_t*>(p)+size_t(y)*pitch_,size_t(w_)*4);
        D3D12_RANGE empty{0,0};readback_->Unmap(0,&empty);
        work_->status=0;if(!SetEvent(request_.h))throw std::runtime_error("XPAR depth signal failed");
        return true;
    }
};
}
