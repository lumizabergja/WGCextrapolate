// Capture-only replacement for the legacy NvFBC adapter interface.
// Reuses the established CUDA RAW mailbox/semaphore path below this file.
bool NvFbcCudaCaptureBackend::NativeRegion(D3D11_BOX& box) const {
    if(!IsWindow(targetWindow_)||IsIconic(targetWindow_)||
       MonitorFromWindow(targetWindow_,MONITOR_DEFAULTTONULL)!=monitor_)return false;
    MONITORINFO info{};info.cbSize=sizeof(info);
    if(!GetMonitorInfoW(monitor_,&info)||!EqualRect(&info.rcMonitor,&outputRect_))return false;
    RECT r{};POINT a{},z{};
    if(!GetClientRect(targetWindow_,&r))return false;
    a={r.left,r.top};z={r.right,r.bottom};
    if(!ClientToScreen(targetWindow_,&a)||!ClientToScreen(targetWindow_,&z))return false;
    // Never silently capture pixels beyond the selected game window's monitor.
    RECT client{a.x,a.y,z.x,z.y};
    RECT crop{};
    if(!IntersectRect(&crop,&client,&outputRect_)||
       crop.right-crop.left<64||crop.bottom-crop.top<64)return false;
    box={UINT(crop.left-outputRect_.left),UINT(crop.top-outputRect_.top),0,
         UINT(crop.right-outputRect_.left),UINT(crop.bottom-outputRect_.top),1};
    return true;
}
bool NvFbcCudaCaptureBackend::CreateSession(std::wstring& e) {
    using Microsoft::WRL::ComPtr;
    ComPtr<IDXGIFactory1> factory;
    HRESULT hr=CreateDXGIFactory1(IID_PPV_ARGS(&factory));
    if(FAILED(hr)){e=L"D3DKMT CreateDXGIFactory1 failed";return false;}
    ComPtr<IDXGIAdapter1> adapter;
    DXGI_OUTPUT_DESC outDesc{};
    bool found=false;
    for(UINT ai=0;!found;++ai){
        ComPtr<IDXGIAdapter1> a;
        hr=factory->EnumAdapters1(ai,&a);
        if(hr==DXGI_ERROR_NOT_FOUND)break;
        if(FAILED(hr)){e=L"D3DKMT adapter enumeration failed";return false;}
        for(UINT oi=0;;++oi){
            ComPtr<IDXGIOutput> o;
            hr=a->EnumOutputs(oi,&o);
            if(hr==DXGI_ERROR_NOT_FOUND)break;
            if(FAILED(hr)){e=L"D3DKMT output enumeration failed";return false;}
            DXGI_OUTPUT_DESC od{};
            if(SUCCEEDED(o->GetDesc(&od))&&od.AttachedToDesktop&&od.Monitor==monitor_){
                adapter=a;outDesc=od;found=true;break;
            }
        }
    }
    if(!found){e=L"D3DKMT selected monitor not found";return false;}
    if(outDesc.Rotation!=DXGI_MODE_ROTATION_IDENTITY){e=L"D3DKMT rotated displays not supported";return false;}
    outputRect_=outDesc.DesktopCoordinates;
    if(!NativeRegion(region_)){e=L"D3DKMT invalid target client area";return false;}
    width_=region_.right-region_.left;height_=region_.bottom-region_.top;
    bufferWidth_=(width_+63u)&~63u; // D3D12 requires 256-byte row pitch.
    maxBufferBytes_=UINT64(bufferWidth_)*4*height_;
    if(width_>4096||height_>4096){e=L"D3DKMT capture exceeds 4096 pixels";return false;}
    hr=D3D11CreateDevice(adapter.Get(),D3D_DRIVER_TYPE_UNKNOWN,nullptr,D3D11_CREATE_DEVICE_BGRA_SUPPORT,
                       nullptr,0,D3D11_SDK_VERSION,&nativeDevice_,nullptr,&nativeContext_);
    if(FAILED(hr)){e=L"D3DKMT D3D11 device failed: "+std::to_wstring(static_cast<unsigned>(hr));return false;}
    if(!native_.Init(nativeDevice_.Get(),adapter.Get(),outDesc)){
        e.assign(native_.detail.begin(),native_.detail.end());return false;
    }
    D3D11_TEXTURE2D_DESC td{};td.Width=width_;td.Height=height_;
    td.MipLevels=td.ArraySize=1;td.Format=DXGI_FORMAT_B8G8R8A8_UNORM;
    td.SampleDesc.Count=1;td.Usage=D3D11_USAGE_DEFAULT;td.BindFlags=D3D11_BIND_SHADER_RESOURCE;
    // CUDA cannot register a texture with D3D11 shared flags. Capture makes
    // one GPU-only copy from the keyed surface into this non-shared texture.
    hr=nativeDevice_->CreateTexture2D(&td,nullptr,&cudaTexture_);
    if(FAILED(hr)){e=L"D3DKMT local CUDA interop texture allocation failed";return false;}
    using GetDevice=int(__stdcall*)(int*,IDXGIAdapter*);
    using ContextCreate=int(__stdcall*)(void**,unsigned,int);
    using Register=int(__stdcall*)(void**,ID3D11Resource*,unsigned);
    auto getDevice=Sym<GetDevice>(cudaDll_,"cuD3D11GetDevice");
    auto createContext=Sym<ContextCreate>(cudaDll_,"cuCtxCreate_v2");
    auto registerResource=Sym<Register>(cudaDll_,"cuGraphicsD3D11RegisterResource");
    destroyContext_=Sym<ContextDestroy>(cudaDll_,"cuCtxDestroy_v2","cuCtxDestroy");
    mapGraphics_=Sym<GraphicsMap>(cudaDll_,"cuGraphicsMapResources");
    unmapGraphics_=Sym<GraphicsMap>(cudaDll_,"cuGraphicsUnmapResources");
    getArray_=Sym<GraphicsArray>(cudaDll_,"cuGraphicsSubResourceGetMappedArray");
    unregisterGraphics_=Sym<GraphicsUnregister>(cudaDll_,"cuGraphicsUnregisterResource");
    copyNative_=Sym<NativeCopy>(cudaDll_,"cuMemcpy2DAsync_v2","cuMemcpy2DAsync");
    if(!getDevice||!createContext||!destroyContext_||!registerResource||!mapGraphics_||
       !unmapGraphics_||!getArray_||!unregisterGraphics_||!copyNative_||!cuCtxSync_){
        e=L"D3DKMT CUDA D3D11 interop exports missing";return false;
    }
    int dev=0;int rc=getDevice(&dev,adapter.Get());
    if(rc){e=L"Selected output is not CUDA-compatible: "+CuResult(rc);return false;}
    rc=createContext(&cudaContext_,0,dev);
    if(rc||!cudaContext_){e=L"D3DKMT CUDA context creation failed: "+CuResult(rc);return false;}
    // Context creation makes it current on the setup thread.
    rc=registerResource(&graphicsResource_,cudaTexture_.Get(),0);
    Pop();
    if(rc||!graphicsResource_){e=L"D3DKMT CUDA texture registration failed: "+CuResult(rc);return false;}
    return true;
}
bool NvFbcCudaCaptureBackend::Init(HWND target,std::wstring& e) {
    Shutdown();
    targetWindow_=target;
    GetWindowThreadProcessId(target,&targetPid_);
    monitor_=MonitorFromWindow(target,MONITOR_DEFAULTTONULL);
    if(!targetPid_||!monitor_){e=L"D3DKMT invalid selected window or monitor";return false;}
    // This is a display-duplication backend. Do not invent a source PID.
    lastSourcePid_=0;
    if(!Load(e)||!CreateSession(e)){Shutdown();return false;}
    return true;
}
NvFbcGrabResult NvFbcCudaCaptureBackend::NativeGrab(LARGE_INTEGER& ts,std::wstring& e,bool nowait) {
    const ULONGLONG deadline=GetTickCount64()+(nowait?0:40);
    do {
        D3D11_BOX current{};
        // Stop instead of recapturing a moved/resized/different-monitor window.
        if(!NativeRegion(current)||current.left!=region_.left||current.top!=region_.top||
           current.right!=region_.right||current.bottom!=region_.bottom){
            e=L"D3DKMT game client geometry changed; Stop then Start.";return NvFbcGrabResult::Recreate;
        }
        const auto status=native_.Grab(nativeContext_.Get(),cudaTexture_.Get(),region_,ts);
        if(status==fgnative::Capture::Result::Frame)return NvFbcGrabResult::Frame;
        if(status!=fgnative::Capture::Result::None){
            e.assign(native_.detail.begin(),native_.detail.end());return NvFbcGrabResult::Fatal;
        }
        if(nowait)break;
        Sleep(1);
    }while(GetTickCount64()<deadline);
    return NvFbcGrabResult::Timeout;
}
bool NvFbcCudaCaptureBackend::Preflight(LARGE_INTEGER& ts,std::wstring& e) {
    if(!cudaContext_||!graphicsResource_){e=L"D3DKMT session unavailable";return false;}
    const auto deadline=GetTickCount64()+5000;
    while(GetTickCount64()<deadline){
        const auto r=NativeGrab(ts,e,false);
        if(r==NvFbcGrabResult::Frame)return true;
        if(r!=NvFbcGrabResult::Timeout)return false;
    }
    e=L"D3DKMT pixel preflight timed out; show moving game content.";return false;
}
void NvFbcCudaCaptureBackend::ReleaseSession() {
    if(cudaContext_){
        std::wstring e;
        if(Push(e)){
            if(cuCtxSync_)cuCtxSync_();
            if(graphicsResource_&&unregisterGraphics_)unregisterGraphics_(graphicsResource_);
            Pop();
        }
        if(destroyContext_)destroyContext_(cudaContext_);
    }
    graphicsResource_=nullptr;cudaContext_=nullptr;
    native_.Reset();
    cudaTexture_.Reset();nativeContext_.Reset();nativeDevice_.Reset();
    targetWindow_=nullptr;monitor_=nullptr;outputRect_={};region_={};
    mapGraphics_=unmapGraphics_=nullptr;getArray_=nullptr;unregisterGraphics_=nullptr;
    destroyContext_=nullptr;copyNative_=nullptr;
}
