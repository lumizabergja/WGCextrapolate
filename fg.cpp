#define WIN32_LEAN_AND_MEAN
#define NOMINMAX
#include <windows.h>
#include <d3d11.h>
#include <dxgi1_5.h>
#include <d3dcompiler.h>
#include <wrl/client.h>
#include <cuda.h>
#include <nvOpticalFlowCuda.h>
#include <algorithm>
#include <array>
#include <atomic>
#include <chrono>
#include <cmath>
#include <cstdint>
#include <cstring>
#include <mutex>
#include <memory>
#include <cwchar>
#include <stdexcept>
#include <string>
#include <thread>
#include <vector>
using Microsoft::WRL::ComPtr;
using Clock=std::chrono::steady_clock;
static std::atomic<bool> running{false};
static HWND launcher{}, combo{}, label{}, startButton{}, stopButton{}, refreshButton{};
// Only the child owns capture/GPU resources. The launcher never waits on a driver call.
struct SharedStatus { alignas(8) volatile LONG64 heartbeat; volatile LONG stop; volatile LONG phase; volatile LONG seq; wchar_t text[512]; };
static SharedStatus* shared=nullptr;
static HANDLE mapping=nullptr, child=nullptr;
static ULONGLONG stopAt=0;
static bool closing=false;
static void beat(LONG phase){if(shared){InterlockedExchange(&shared->phase,phase);InterlockedExchange64(&shared->heartbeat,static_cast<LONG64>(GetTickCount64()));}}
static void requestStop(){if(shared){InterlockedExchange(&shared->stop,1);if(!stopAt)stopAt=GetTickCount64();}}
static constexpr UINT statusMsg=WM_APP+1, doneMsg=WM_APP+2;
static void status(const std::wstring& s){if(shared){InterlockedIncrement(&shared->seq);wcsncpy_s(shared->text,_countof(shared->text),s.c_str(),_TRUNCATE);InterlockedIncrement(&shared->seq);}else if(launcher)SetWindowTextW(label,s.c_str());}
static void err(const char* s,long long n=0){throw std::runtime_error(std::string(s)+(n?" ("+std::to_string(n)+")":""));}
static void hr(HRESULT h,const char* s){if(FAILED(h))err(s,(long)h);}
static void ck(CUresult r,const char* s){if(r!=CUDA_SUCCESS)err(s,r);}
static void ofck(NV_OF_STATUS r,const char* s){if(r!=NV_OF_SUCCESS)err(s,r);}
struct Library{
 HMODULE h{}; explicit Library(const wchar_t* name){h=LoadLibraryExW(name,nullptr,LOAD_LIBRARY_SEARCH_SYSTEM32);if(!h)err("Load NVIDIA system driver DLL",GetLastError());}
 ~Library(){if(h)FreeLibrary(h);}
 template<class T>T get(const char* n){auto p=GetProcAddress(h,n);if(!p)err(n,GetLastError());return reinterpret_cast<T>(p);}
};
struct Cuda{
 Library lib{L"nvcuda.dll"};
#define FN(member,fn,symbol) decltype(&fn) member=lib.get<decltype(&fn)>(symbol)
 FN(init,cuInit,"cuInit"); FN(getCtx,cuCtxGetCurrent,"cuCtxGetCurrent"); FN(setCtx,cuCtxSetCurrent,"cuCtxSetCurrent");
 FN(getDev,cuCtxGetDevice,"cuCtxGetDevice"); FN(getLuid,cuDeviceGetLuid,"cuDeviceGetLuid");
 FN(alloc,cuMemAlloc,"cuMemAlloc_v2"); FN(free,cuMemFree,"cuMemFree_v2");
 FN(copy,cuMemcpy2DAsync,"cuMemcpy2DAsync_v2");
 FN(stream,cuStreamCreate,"cuStreamCreate"); FN(sync,cuStreamSynchronize,"cuStreamSynchronize"); FN(endStream,cuStreamDestroy,"cuStreamDestroy_v2");
 FN(event,cuEventCreate,"cuEventCreate"); FN(record,cuEventRecord,"cuEventRecord"); FN(query,cuEventQuery,"cuEventQuery"); FN(endEvent,cuEventDestroy,"cuEventDestroy_v2");
 using Register=CUresult(CUDAAPI*)(CUgraphicsResource*,ID3D11Resource*,unsigned int); Register reg=lib.get<Register>("cuGraphicsD3D11RegisterResource");
 FN(unreg,cuGraphicsUnregisterResource,"cuGraphicsUnregisterResource"); FN(map,cuGraphicsMapResources,"cuGraphicsMapResources"); FN(unmap,cuGraphicsUnmapResources,"cuGraphicsUnmapResources");
 FN(array,cuGraphicsSubResourceGetMappedArray,"cuGraphicsSubResourceGetMappedArray");
#undef FN
 Cuda(){ck(init(0),"cuInit");}
};
template<class T> constexpr DWORD ver(unsigned rev){return DWORD(sizeof(T))|(rev<<16)|0x70000000u;}
struct FbcStatus{DWORD version,flags,sdk,adapter;void* priv;DWORD privSize,reserved[59];void* pointers[31];};
struct FbcCreate{DWORD version,iface,maxW,maxH;void* device;void* priv;DWORD privSize,interfaceVersion;void* obj;DWORD adapter,sdk;void* ctx;void* priv2;DWORD priv2Size,reserved[55];void* pointers[27];};
struct FbcInfo{DWORD width,height,pitch,reserved,overlay,recreate,first,cursor,protectedContent,internal,stereo,igpu,sourcePid,reserved3,reserved2[13];};
struct FbcSetup{DWORD version,flags;void* cursor;DWORD format,reserved[61];void* pointers[31];};
struct FbcGrab{DWORD version,flags;CUdeviceptr buffer;FbcInfo* info;DWORD waitMs,reserved[61];void* pointers[30];};
static_assert(sizeof(FbcStatus)==512 && sizeof(FbcCreate)==512 && sizeof(FbcInfo)==108 && sizeof(FbcSetup)==512 && sizeof(FbcGrab)==512,"NvFBC x64 ABI");
struct Frame {CUdeviceptr pixels{};UINT w{},h{},pitch{};Clock::time_point stamp{};uint64_t id{};int state{};};
struct Capture{
 Cuda& cu; Library lib{L"NvFBC64.dll"}; void* obj{}; CUcontext ctx{}; DWORD capacity{},pid{};
 using Grab=int(WINAPI*)(void*,FbcGrab*); using Release=int(WINAPI*)(void*);
 Grab grab{};Release release{};
 std::array<Frame,3> slots{};std::mutex mutex;std::atomic<bool> alive{false};std::thread producer;std::string failure;uint64_t seq=0;
 explicit Capture(Cuda& c):cu(c){}
 void init(DWORD target){
  pid=target;struct PidStatus{DWORD version,reserved[2],flags,tail[44];};
  PidStatus p{};p.version=ver<PidStatus>(1);FbcStatus s{};s.version=ver<FbcStatus>(2);s.priv=&p;s.privSize=sizeof p;
  auto result=lib.get<int(WINAPI*)(FbcStatus*)>("NvFBC_GetStatusEx")(&s);
  if(result)err("NvFBC_GetStatusEx",result);if(!(s.flags&1))err("NvFBC capture unavailable");
  struct PidSelection{DWORD version,enable,pid,reserved[47];};PidSelection select{};select.version=ver<PidSelection>(1);select.enable=1;select.pid=pid;
  // Legacy Windows driver-specific ABI. No display-capture fallback.
  DWORD compatibility[4]={0xaef57ac5u,0x401d1a39u,0x1b856bbeu,0x9ed0cebau};
  FbcCreate c{};c.version=ver<FbcCreate>(2);c.iface=0x1007;c.priv=compatibility;c.privSize=sizeof compatibility;c.priv2=&select;c.priv2Size=sizeof select;
  result=lib.get<int(WINAPI*)(FbcCreate*)>("NvFBC_CreateEx")(&c);if(result||!c.obj)err("NvFBC CUDA PID session creation",result);
  obj=c.obj;auto v=*reinterpret_cast<void***>(obj);grab=reinterpret_cast<Grab>(v[2]);release=reinterpret_cast<Release>(v[5]);
  ck(cu.getCtx(&ctx),"NvFBC CUDA context");if(!ctx)err("NvFBC did not supply a CUDA context");
  result=reinterpret_cast<int(WINAPI*)(void*,DWORD*)>(v[0])(obj,&capacity);if(result||!capacity)err("NvFBC allocation size",result);
  for(auto& f:slots)ck(cu.alloc(&f.pixels,capacity),"Allocate capture GPU buffer");
  FbcSetup setup{};setup.version=ver<FbcSetup>(1);result=reinterpret_cast<int(WINAPI*)(void*,FbcSetup*)>(v[1])(obj,&setup);if(result)err("NvFBC CUDA setup",result);
 }
 bool capture(Frame& f){
  FbcInfo i{};FbcGrab g{};g.version=ver<FbcGrab>(1);g.flags=0x10;g.waitMs=16;g.buffer=f.pixels;g.info=&i;
  int r=grab(obj,&g);if(i.recreate||i.protectedContent)err("NvFBC invalidated or protected capture",r);
  if(r)err("NvFBC CUDA grab",r);
  if(!i.width||!i.height||i.sourcePid!=pid)return false;
  if(i.width>16384||i.height>16384||i.pitch<i.width||uint64_t(i.pitch)*4*(i.height-1)+uint64_t(i.width)*4>capacity)err("Invalid capture dimensions/pitch");
  f.w=i.width;f.h=i.height;f.pitch=i.pitch;f.stamp=Clock::now();f.id=++seq;return true;
 }
 void begin(HWND target){
  alive=true;producer=std::thread([this,target]{
   try{ck(cu.setCtx(ctx),"Set capture CUDA context");auto last=Clock::now();
    while(alive&&running){
     if(!IsWindow(target))break;
     DWORD fg=0;GetWindowThreadProcessId(GetForegroundWindow(),&fg);if(fg!=pid){last=Clock::now();Sleep(2);continue;}
     int idx=-1;{std::lock_guard<std::mutex> l(mutex);for(int j=0;j<3;j++)if(slots[j].state==0){idx=j;break;}
      if(idx<0)for(int j=0;j<3;j++)if(slots[j].state==1&&(idx<0||slots[j].id<slots[idx].id))idx=j;
      if(idx>=0)slots[idx].state=2;}
     if(idx<0){Sleep(0);continue;}
     bool ok=capture(slots[idx]);{std::lock_guard<std::mutex> l(mutex);slots[idx].state=ok?1:0;}
     if(ok)last=Clock::now();else if(Clock::now()-last>std::chrono::seconds(3))err("No verified target-PID NvFBC frames (zero/mismatched source PID rejected)");
    }
   }catch(const std::exception& e){std::lock_guard<std::mutex> l(mutex);failure=e.what();}
   cu.setCtx(nullptr);alive=false;
  });
 }
 int take(){std::lock_guard<std::mutex> l(mutex);if(!failure.empty())throw std::runtime_error(failure);int best=-1;
  for(int j=0;j<3;j++)if(slots[j].state==1&&(best<0||slots[j].id>slots[best].id))best=j;
  if(best>=0){for(int j=0;j<3;j++)if(slots[j].state==1)slots[j].state=0;slots[best].state=3;}return best;
 }
 void put(int i){std::lock_guard<std::mutex> l(mutex);slots[i].state=0;}
 ~Capture(){alive=false;if(producer.joinable())producer.join();if(ctx){cu.setCtx(ctx);for(auto& f:slots)if(f.pixels)cu.free(f.pixels);}if(obj&&release)release(obj);}
};
struct Target{HWND wnd;DWORD pid;std::wstring name;};
static std::vector<Target> targets;
static BOOL CALLBACK enumWin(HWND h,LPARAM){if(!IsWindowVisible(h)||GetWindow(h,GW_OWNER))return TRUE;DWORD pid=0;GetWindowThreadProcessId(h,&pid);if(!pid||pid==GetCurrentProcessId())return TRUE;wchar_t name[256]{};GetWindowTextW(h,name,256);RECT r{};GetClientRect(h,&r);if(!name[0]||r.right<320||r.bottom<200)return TRUE;targets.push_back({h,pid,std::wstring(name)+L" [PID "+std::to_wstring(pid)+L"]"});return TRUE;}
static void refresh(){targets.clear();SendMessageW(combo,CB_RESETCONTENT,0,0);EnumWindows(enumWin,0);for(auto& t:targets)SendMessageW(combo,CB_ADDSTRING,0,(LPARAM)t.name.c_str());if(!targets.empty())SendMessageW(combo,CB_SETCURSEL,0,0);}
static LRESULT CALLBACK overlayProc(HWND h,UINT m,WPARAM w,LPARAM l){if(m==WM_NCHITTEST)return HTTRANSPARENT;if(m==WM_MOUSEACTIVATE)return MA_NOACTIVATE;if(m==WM_ERASEBKGND)return 1;return DefWindowProcW(h,m,w,l);}
static const char* shader=R"(
Texture2D<float4> Color:register(t0);
Texture2D<int2> Motion:register(t1);
SamplerState smp:register(s0);
cbuffer Params:register(b0){float2 invSize;float alpha;float padding;};
struct V{float4 pos:SV_POSITION;float2 uv:TEXCOORD0;};
V vs(uint id:SV_VertexID){V v;v.uv=float2((id<<1)&2,id&2);v.pos=float4(v.uv*float2(2,-2)+float2(-1,1),0,1);return v;}
float2 flow(float2 uv){uint w,h;Motion.GetDimensions(w,h);float2 q=uv*float2(w,h)-0.5;int2 p=int2(floor(q));float2 f=frac(q);int2 lim=int2(w,h)-1;float2 a=Motion.Load(int3(clamp(p,int2(0,0),lim),0));float2 b=Motion.Load(int3(clamp(p+int2(1,0),int2(0,0),lim),0));float2 c=Motion.Load(int3(clamp(p+int2(0,1),int2(0,0),lim),0));float2 d=Motion.Load(int3(clamp(p+1,int2(0,0),lim),0));return lerp(lerp(a,b,f.x),lerp(c,d,f.x),f.y)*invSize/32.0;}
float4 ps(V v):SV_Target{if(alpha<=0)return float4(Color.SampleLevel(smp,v.uv,0).rgb,1);float2 q=v.uv+alpha*flow(v.uv);q=v.uv+alpha*flow(saturate(q));float2 e=min(q,1-q);float valid=saturate(min(e.x/invSize.x,e.y/invSize.y));return float4(lerp(Color.SampleLevel(smp,v.uv,0).rgb,Color.SampleLevel(smp,saturate(q),0).rgb,valid),1);}
)";
struct Texture{
 Cuda& cu;ComPtr<ID3D11Texture2D> tex;ComPtr<ID3D11ShaderResourceView> srv;CUgraphicsResource resource{};
 explicit Texture(Cuda& c):cu(c){}
 void init(ID3D11Device* d,UINT w,UINT h,DXGI_FORMAT fmt){
  D3D11_TEXTURE2D_DESC t{};t.Width=w;t.Height=h;t.MipLevels=t.ArraySize=1;t.Format=fmt;t.SampleDesc.Count=1;t.Usage=D3D11_USAGE_DEFAULT;t.BindFlags=D3D11_BIND_SHADER_RESOURCE;
  hr(d->CreateTexture2D(&t,nullptr,&tex),"Create GPU interop texture");hr(d->CreateShaderResourceView(tex.Get(),nullptr,&srv),"Create texture SRV");
  ck(cu.reg(&resource,tex.Get(),0),"Register CUDA/D3D11 texture");
 }
 void upload(CUdeviceptr ptr,size_t pitch,size_t bytes,UINT height,CUstream s){
  ck(cu.map(1,&resource,s),"Map CUDA/D3D11 texture");
  try{CUarray a{};ck(cu.array(&a,resource,0,0),"Mapped D3D11 array");CUDA_MEMCPY2D c{};c.srcMemoryType=CU_MEMORYTYPE_DEVICE;c.srcDevice=ptr;c.srcPitch=pitch;c.dstMemoryType=CU_MEMORYTYPE_ARRAY;c.dstArray=a;c.WidthInBytes=bytes;c.Height=height;ck(cu.copy(&c,s),"GPU texture transfer");}
  catch(...){cu.unmap(1,&resource,s);throw;}
  ck(cu.unmap(1,&resource,s),"Unmap CUDA/D3D11 texture");
 }
 ~Texture(){if(resource)cu.unreg(resource);}
};
struct Presenter{
 Cuda& cu;HWND hwnd{};HANDLE waitable{};ComPtr<ID3D11Device> dev;ComPtr<ID3D11DeviceContext> dc;ComPtr<IDXGISwapChain2> swap;
 ComPtr<ID3D11RenderTargetView> rtv;ComPtr<ID3D11VertexShader> vs;ComPtr<ID3D11PixelShader> ps;ComPtr<ID3D11SamplerState> sampler;ComPtr<ID3D11Buffer> params;
 UINT width{},height{};bool visible=false,permit=false;
 explicit Presenter(Cuda& c):cu(c){}
 void init(const Target& t){
  MONITORINFOEXW mi{};mi.cbSize=sizeof mi;if(!GetMonitorInfoW(MonitorFromWindow(t.wnd,MONITOR_DEFAULTTONEAREST),reinterpret_cast<MONITORINFO*>(&mi)))err("Monitor info");
  DEVMODEW dm{};dm.dmSize=sizeof dm;if(!EnumDisplaySettingsW(mi.szDevice,ENUM_CURRENT_SETTINGS,&dm)||dm.dmDisplayFrequency<319||dm.dmDisplayFrequency>321)err("Set monitor to 320 Hz first");
  width=mi.rcMonitor.right-mi.rcMonitor.left;height=mi.rcMonitor.bottom-mi.rcMonitor.top;
  hwnd=CreateWindowExW(WS_EX_TOPMOST|WS_EX_NOACTIVATE|WS_EX_TRANSPARENT|WS_EX_LAYERED|WS_EX_TOOLWINDOW,L"FG320Overlay",L"FG320 output",WS_POPUP,mi.rcMonitor.left,mi.rcMonitor.top,width,height,nullptr,nullptr,GetModuleHandleW(nullptr),nullptr);
  if(!hwnd)err("Create output window",GetLastError());if(!SetLayeredWindowAttributes(hwnd,0,255,LWA_ALPHA))err("Click-through layered overlay",GetLastError());if(!SetWindowDisplayAffinity(hwnd,WDA_EXCLUDEFROMCAPTURE))err("Presenter capture exclusion",GetLastError());
  DWORD affinity=0;if(!GetWindowDisplayAffinity(hwnd,&affinity)||affinity!=WDA_EXCLUDEFROMCAPTURE)err("Capture exclusion not confirmed");
  CUdevice device{};char luid[8]{};unsigned mask=0;ck(cu.getDev(&device),"CUDA device");ck(cu.getLuid(luid,&mask,device),"CUDA device LUID");
  ComPtr<IDXGIFactory2> factory;hr(CreateDXGIFactory1(IID_PPV_ARGS(&factory)),"DXGI factory");ComPtr<IDXGIAdapter1> adapter;
  for(UINT i=0;;i++){ComPtr<IDXGIAdapter1> a;if(factory->EnumAdapters1(i,&a)==DXGI_ERROR_NOT_FOUND)break;DXGI_ADAPTER_DESC1 desc{};hr(a->GetDesc1(&desc),"Adapter description");if(!memcmp(&desc.AdapterLuid,luid,8)){adapter=a;break;}}
  if(!adapter)err("CUDA/D3D11 adapter LUID mismatch");D3D_FEATURE_LEVEL fl=D3D_FEATURE_LEVEL_11_0;
  hr(D3D11CreateDevice(adapter.Get(),D3D_DRIVER_TYPE_UNKNOWN,nullptr,0,&fl,1,D3D11_SDK_VERSION,&dev,nullptr,&dc),"D3D11 device");
  ComPtr<IDXGIFactory5> f5;hr(factory.As(&f5),"DXGI tearing query");BOOL tearing=FALSE;hr(f5->CheckFeatureSupport(DXGI_FEATURE_PRESENT_ALLOW_TEARING,&tearing,sizeof tearing),"Tearing support");if(!tearing)err("DXGI tearing unavailable");
  DXGI_SWAP_CHAIN_DESC1 sd{};sd.Width=width;sd.Height=height;sd.Format=DXGI_FORMAT_B8G8R8A8_UNORM;sd.SampleDesc.Count=1;sd.BufferUsage=DXGI_USAGE_RENDER_TARGET_OUTPUT;sd.BufferCount=2;sd.SwapEffect=DXGI_SWAP_EFFECT_FLIP_DISCARD;sd.Scaling=DXGI_SCALING_STRETCH;sd.Flags=DXGI_SWAP_CHAIN_FLAG_FRAME_LATENCY_WAITABLE_OBJECT|DXGI_SWAP_CHAIN_FLAG_ALLOW_TEARING;
  ComPtr<IDXGISwapChain1> sc;hr(factory->CreateSwapChainForHwnd(dev.Get(),hwnd,&sd,nullptr,nullptr,&sc),"Flip-discard swapchain");hr(sc.As(&swap),"Swapchain2");factory->MakeWindowAssociation(hwnd,DXGI_MWA_NO_ALT_ENTER);hr(swap->SetMaximumFrameLatency(1),"Maximum latency 1");waitable=swap->GetFrameLatencyWaitableObject();if(!waitable)err("Missing frame latency waitable handle");
  ComPtr<ID3D11Texture2D> back;hr(swap->GetBuffer(0,IID_PPV_ARGS(&back)),"Back buffer");hr(dev->CreateRenderTargetView(back.Get(),nullptr,&rtv),"Backbuffer RTV");
  auto compile=[&](const char* entry,const char* profile){ComPtr<ID3DBlob> b,errors;HRESULT h=D3DCompile(shader,strlen(shader),"FG320",nullptr,nullptr,entry,profile,D3DCOMPILE_OPTIMIZATION_LEVEL3,0,&b,&errors);if(FAILED(h)){if(errors)throw std::runtime_error(static_cast<const char*>(errors->GetBufferPointer()));hr(h,"Shader compile");}return b;};
  auto v=compile("vs","vs_5_0"),p=compile("ps","ps_5_0");hr(dev->CreateVertexShader(v->GetBufferPointer(),v->GetBufferSize(),nullptr,&vs),"Vertex shader");hr(dev->CreatePixelShader(p->GetBufferPointer(),p->GetBufferSize(),nullptr,&ps),"Pixel shader");
  D3D11_SAMPLER_DESC ss{};ss.Filter=D3D11_FILTER_MIN_MAG_MIP_LINEAR;ss.AddressU=ss.AddressV=ss.AddressW=D3D11_TEXTURE_ADDRESS_CLAMP;ss.MaxLOD=D3D11_FLOAT32_MAX;ss.ComparisonFunc=D3D11_COMPARISON_NEVER;hr(dev->CreateSamplerState(&ss,&sampler),"Sampler");D3D11_BUFFER_DESC cb{};cb.ByteWidth=16;cb.Usage=D3D11_USAGE_DEFAULT;cb.BindFlags=D3D11_BIND_CONSTANT_BUFFER;hr(dev->CreateBuffer(&cb,nullptr,&params),"Shader constants");
 }
 void show(bool yes){if(yes==visible)return;visible=yes;if(yes)SetWindowPos(hwnd,HWND_TOPMOST,0,0,0,0,SWP_NOMOVE|SWP_NOSIZE|SWP_NOACTIVATE|SWP_SHOWWINDOW);else ShowWindow(hwnd,SW_HIDE);}
 void pump(){MSG m{};while(PeekMessageW(&m,nullptr,0,0,PM_REMOVE)){TranslateMessage(&m);DispatchMessageW(&m);}}
 bool ready(){if(!permit)permit=WaitForSingleObject(waitable,0)==WAIT_OBJECT_0;return permit;}
 bool draw(Texture& color,Texture* motion,UINT w,UINT h,float alpha){
  const float c[4]={1.f/w,1.f/h,alpha,0};dc->UpdateSubresource(params.Get(),0,nullptr,c,0,0);
  auto target=rtv.Get();dc->OMSetRenderTargets(1,&target,nullptr);D3D11_VIEWPORT vp{0,0,float(width),float(height),0,1};dc->RSSetViewports(1,&vp);dc->IASetPrimitiveTopology(D3D11_PRIMITIVE_TOPOLOGY_TRIANGLELIST);
  dc->VSSetShader(vs.Get(),nullptr,0);dc->PSSetShader(ps.Get(),nullptr,0);ID3D11ShaderResourceView* sr[2]={color.srv.Get(),motion?motion->srv.Get():nullptr};dc->PSSetShaderResources(0,2,sr);auto s=sampler.Get();dc->PSSetSamplers(0,1,&s);auto b=params.Get();dc->PSSetConstantBuffers(0,1,&b);dc->Draw(3,0);
  ID3D11ShaderResourceView* none[2]={};dc->PSSetShaderResources(0,2,none);HRESULT result=swap->Present(0,DXGI_PRESENT_ALLOW_TEARING|DXGI_PRESENT_DO_NOT_WAIT);if(result==DXGI_ERROR_WAS_STILL_DRAWING)return false;hr(result,"Present");if(result!=S_OK)return false;permit=false;return true;
 }
 ~Presenter(){if(dc){dc->ClearState();dc->Flush();}if(waitable)CloseHandle(waitable);swap.Reset();if(hwnd)DestroyWindow(hwnd);}
};
struct Flow{
 Cuda& cu;Library lib{L"nvofapi64.dll"};NV_OF_CUDA_API_FUNCTION_LIST api{};NvOFHandle handle{};std::array<NvOFGPUBufferHandle,2> inputs{};NvOFGPUBufferHandle output{};
 CUstream in{},out{};CUevent complete{};UINT w{},h{},fw{},fh{};int prev=-1;bool pending=false,available=false;uint64_t pairId=0,stagedId=0;Clock::time_point stagedTime{},pairPrev{},pairNow{};
 explicit Flow(Cuda& c):cu(c){}
 void init(CUcontext ctx,UINT x,UINT y){
  w=x;h=y;fw=(x+3)/4;fh=(y+3)/4;ofck(lib.get<decltype(&NvOFAPICreateInstanceCuda)>("NvOFAPICreateInstanceCuda")(NV_OF_API_VERSION,&api),"NvOFA API");
  ofck(api.nvCreateOpticalFlowCuda(ctx,&handle),"NvOFA CUDA context");NV_OF_INIT_PARAMS p{};p.width=w;p.height=h;p.outGridSize=NV_OF_OUTPUT_VECTOR_GRID_SIZE_4;p.mode=NV_OF_MODE_OPTICALFLOW;p.perfLevel=NV_OF_PERF_LEVEL_FAST;ofck(api.nvOFInit(handle,&p),"NvOFA native FAST 4x4");
  ck(cu.stream(&in,CU_STREAM_NON_BLOCKING),"Upload stream");ck(cu.stream(&out,CU_STREAM_NON_BLOCKING),"Flow stream");ck(cu.event(&complete,CU_EVENT_DISABLE_TIMING),"Flow event");ofck(api.nvOFSetIOCudaStreams(handle,in,out),"NvOFA streams");
  NV_OF_BUFFER_DESCRIPTOR b{};b.width=w;b.height=h;b.bufferUsage=NV_OF_BUFFER_USAGE_INPUT;b.bufferFormat=NV_OF_BUFFER_FORMAT_ABGR8;for(auto& v:inputs)ofck(api.nvOFCreateGPUBufferCuda(handle,&b,NV_OF_CUDA_BUFFER_TYPE_CUDEVICEPTR,&v),"NvOFA input");
  b.width=fw;b.height=fh;b.bufferUsage=NV_OF_BUFFER_USAGE_OUTPUT;b.bufferFormat=NV_OF_BUFFER_FORMAT_SHORT2;ofck(api.nvOFCreateGPUBufferCuda(handle,&b,NV_OF_CUDA_BUFFER_TYPE_CUDEVICEPTR,&output),"NvOFA vectors");
 }
 size_t pitch(NvOFGPUBufferHandle b){NV_OF_CUDA_BUFFER_STRIDE_INFO s{};ofck(api.nvOFGPUBufferGetStrideInfo(b,&s),"NvOFA stride");if(!s.numPlanes)err("NvOFA empty stride");return s.strideInfo[0].strideXInBytes;}
 void poll(){if(!pending)return;auto r=cu.query(complete);if(r==CUDA_ERROR_NOT_READY)return;ck(r,"NvOFA completion");pending=false;available=true;}
 void reset(){if(!pending){prev=-1;available=false;stagedId=0;}}
 void update(const Frame& f,Texture& color,Texture& motion){
  poll();color.upload(f.pixels,size_t(f.pitch)*4,size_t(w)*4,h,in);
  int next=prev<0?0:1-prev;
  if(!pending){CUDA_MEMCPY2D c{};c.srcMemoryType=CU_MEMORYTYPE_DEVICE;c.srcDevice=f.pixels;c.srcPitch=size_t(f.pitch)*4;c.dstMemoryType=CU_MEMORYTYPE_DEVICE;c.dstDevice=api.nvOFGPUBufferGetCUdeviceptr(inputs[next]);c.dstPitch=pitch(inputs[next]);c.WidthInBytes=size_t(w)*4;c.Height=h;ck(cu.copy(&c,in),"NvOFA input GPU transfer");}
  ck(cu.sync(in),"Finish source transfer"); // raw capture slot may now be reused
  if(pending)return;
  available=false;
  if(prev>=0){NV_OF_EXECUTE_INPUT_PARAMS i{};i.inputFrame=inputs[next];i.referenceFrame=inputs[prev];i.disableTemporalHints=(stagedId+1==f.id&&f.stamp-stagedTime<std::chrono::milliseconds(100))?NV_OF_FALSE:NV_OF_TRUE;NV_OF_EXECUTE_OUTPUT_PARAMS o{};o.outputBuffer=output;
   ofck(api.nvOFExecute(handle,&i,&o),"NvOFA backward flow");motion.upload(api.nvOFGPUBufferGetCUdeviceptr(output),pitch(output),size_t(fw)*4,fh,out);ck(cu.record(complete,out),"Publish motion completion");pairId=f.id;pairPrev=stagedTime;pairNow=f.stamp;pending=true;
  }prev=next;stagedId=f.id;stagedTime=f.stamp;
 }
 ~Flow(){if(in)cu.sync(in);if(out)cu.sync(out);if(handle){for(auto b:inputs)if(b)api.nvOFDestroyGPUBufferCuda(b);if(output)api.nvOFDestroyGPUBufferCuda(output);api.nvOFDestroy(handle);}if(complete)cu.endEvent(complete);if(in)cu.endStream(in);if(out)cu.endStream(out);}
};
struct HiResTimer {
 HANDLE timer=CreateWaitableTimerExW(nullptr,nullptr,0x00000002,TIMER_ALL_ACCESS);
 HiResTimer(){if(!timer)err("High resolution timer unavailable",GetLastError());}
 void wait(){LARGE_INTEGER d{};d.QuadPart=-4000;if(!SetWaitableTimer(timer,&d,0,nullptr,nullptr,FALSE))err("Set high resolution timer",GetLastError());WaitForSingleObject(timer,INFINITE);}
 ~HiResTimer(){if(timer)CloseHandle(timer);}
};
static void run(Target target){
 try{
  beat(1);status(L"Switch to the selected game. F10 stops FG.");
  while(running){beat(1);DWORD p=0;GetWindowThreadProcessId(GetForegroundWindow(),&p);if(p==target.pid)break;if(!IsWindow(target.wnd))err("Selected window closed");Sleep(5);}
  if(running){
   beat(2);Cuda cu;Capture cap(cu);cap.init(target.pid);beat(3);Presenter pr(cu);pr.init(target);cap.begin(target.wnd);
   std::array<std::unique_ptr<Texture>,3> colors;std::unique_ptr<Texture> motion;std::unique_ptr<Flow> flow;
   UINT w=0,h=0;int current=-1;uint64_t id=0,shown=0;Clock::time_point frameTime{};
   HiResTimer pacingTimer; constexpr auto period=std::chrono::nanoseconds(3125000);
   auto deadline=Clock::now(),report=deadline;unsigned real=0,pred=0,miss=0;
   bool focusBefore=false;auto lastSource=Clock::now(),lastPresent=lastSource,focusStart=lastSource;
   while(running&&IsWindow(target.wnd)){
    beat(4);pr.pump();DWORD fg=0;GetWindowThreadProcessId(GetForegroundWindow(),&fg);bool focus=fg==target.pid&&!IsIconic(target.wnd);
    if(!focus){pr.show(false);focusBefore=false;Sleep(2);continue;}
    if(!focusBefore){deadline=Clock::now();focusStart=lastSource=lastPresent=deadline;focusBefore=true;shown=0;if(flow)flow->reset();}
    int idx=cap.take();
    if(idx>=0){const Frame& f=cap.slots[idx];
     if(!flow){beat(5);w=f.w;h=f.h;for(auto& c:colors){c=std::make_unique<Texture>(cu);c->init(pr.dev.Get(),w,h,DXGI_FORMAT_B8G8R8A8_UNORM);}motion=std::make_unique<Texture>(cu);motion->init(pr.dev.Get(),(w+3)/4,(h+3)/4,DXGI_FORMAT_R16G16_SINT);flow=std::make_unique<Flow>(cu);flow->init(cap.ctx,w,h);status(L"NvFBC PID confirmed; Dynamic 320 running. F10 stops.");}
     if(w!=f.w||h!=f.h)err("Native capture size changed; restart FG");
     beat(6);current=(current+1)%3;flow->update(f,*colors[current],*motion);id=f.id;frameTime=f.stamp;lastSource=Clock::now();cap.put(idx);
    }
    if(!cap.alive){cap.take();err("NvFBC capture stopped");}
    if(flow)flow->poll();
    auto now=Clock::now();
    if(now>=deadline){auto late=(now-deadline)/period;if(late>0){miss+=static_cast<unsigned>(late);deadline+=period*late;}deadline+=period;
     bool submitted=false;
     if(current>=0){
      const bool isReal=shown!=id;
      double a=0;
      if(!isReal&&flow->available&&flow->pairId==id&&flow->pairNow>flow->pairPrev)
       a=std::chrono::duration<double>(now-frameTime).count()/std::chrono::duration<double>(flow->pairNow-flow->pairPrev).count();
      const bool canPredict=!isReal&&a>0&&a<=1.25;
      // Do not consume the auto-reset readiness signal unless there is work.
      // Reveal a valid-source overlay before first wait; hidden swapchains may not signal.
      if(isReal&&!pr.visible){pr.show(true);lastPresent=now;}
      if((isReal||canPredict)&&pr.ready()){
       beat(7);
       submitted=pr.draw(*colors[current],isReal?nullptr:motion.get(),w,h,isReal?0.f:float(a));
       if(submitted){lastPresent=Clock::now();if(isReal){shown=id;++real;}else ++pred;}
      }
     }
     if(!submitted)++miss;
    }
    if(now-focusStart>std::chrono::seconds(3)&&now-lastSource>std::chrono::milliseconds(300)){pr.show(false);err("NvFBC source stalled; overlay removed");}
    if(pr.visible&&now-lastPresent>std::chrono::milliseconds(300)){pr.show(false);err("Presentation stalled; overlay removed");}
    if(now-report>=std::chrono::seconds(1)){double secs=std::chrono::duration<double>(now-report).count();status(L"Submitted/s: real "+std::to_wstring(int(real/secs))+L", predicted "+std::to_wstring(int(pred/secs))+L", missed "+std::to_wstring(int(miss/secs))+L" | F10 stops");real=pred=miss=0;report=now;}
    auto left=deadline-Clock::now();if(left>std::chrono::microseconds(800))pacingTimer.wait();else SwitchToThread();
   }
   pr.show(false);beat(8);cap.alive=false;if(cap.producer.joinable())cap.producer.join();
  }
  status(L"Stopped. Select a game and Start.");
 }catch(const std::exception& e){std::string s=e.what();status(L"FG error: "+std::wstring(s.begin(),s.end()));}
 running=false;
}
static HWND control(HWND parent,const wchar_t* cls,const wchar_t* txt,DWORD style,int x,int y,int w,int h,int id){HWND c=CreateWindowW(cls,txt,WS_CHILD|WS_VISIBLE|style,x,y,w,h,parent,reinterpret_cast<HMENU>(static_cast<INT_PTR>(id)),GetModuleHandleW(nullptr),nullptr);SendMessageW(c,WM_SETFONT,(WPARAM)GetStockObject(DEFAULT_GUI_FONT),TRUE);return c;}
static void buttons(bool active){EnableWindow(startButton,!active);EnableWindow(refreshButton,!active);EnableWindow(combo,!active);EnableWindow(stopButton,active);}
static void closeWorker(){
 if(child){CloseHandle(child);child=nullptr;}
 if(shared){UnmapViewOfFile(shared);shared=nullptr;}
 if(mapping){CloseHandle(mapping);mapping=nullptr;}
 stopAt=0;running=false;buttons(false);
}
static void launchWorker(const Target& t){
 wchar_t exe[32768]{};DWORD n=GetModuleFileNameW(nullptr,exe,_countof(exe));if(!n||n>=_countof(exe))err("Get FG executable path");
 std::wstring name=L"Local\\FG320-"+std::to_wstring(GetCurrentProcessId())+L"-"+std::to_wstring(GetTickCount64());
 mapping=CreateFileMappingW(INVALID_HANDLE_VALUE,nullptr,PAGE_READWRITE,0,sizeof(SharedStatus),name.c_str());if(!mapping)err("Create worker status mapping",GetLastError());
 shared=static_cast<SharedStatus*>(MapViewOfFile(mapping,FILE_MAP_ALL_ACCESS,0,0,sizeof(SharedStatus)));if(!shared)err("Map worker status",GetLastError());
 ZeroMemory(shared,sizeof(*shared));beat(1);
 std::wstring cmd=L"\""+std::wstring(exe)+L"\" --worker "+std::to_wstring(reinterpret_cast<uintptr_t>(t.wnd))+L" "+std::to_wstring(t.pid)+L" "+std::to_wstring(GetCurrentProcessId())+L" "+name;
 STARTUPINFOW si{};si.cb=sizeof si;PROCESS_INFORMATION pi{};
 if(!CreateProcessW(exe,cmd.data(),nullptr,nullptr,FALSE,0,nullptr,nullptr,&si,&pi))err("Launch FG worker",GetLastError());
 CloseHandle(pi.hThread);child=pi.hProcess;running=true;stopAt=0;buttons(true);ShowWindow(launcher,SW_MINIMIZE);
}
static void monitorWorker(){
 if(!child)return;
 const auto now=GetTickCount64();
 LONG a=InterlockedCompareExchange(&shared->seq,0,0);
 if(!(a&1)){wchar_t buf[512]{};memcpy(buf,shared->text,sizeof buf);buf[511]=0;LONG b=InterlockedCompareExchange(&shared->seq,0,0);if(a==b&&buf[0])SetWindowTextW(label,buf);}
 DWORD exit=0;GetExitCodeProcess(child,&exit);
 if(WaitForSingleObject(child,0)==WAIT_OBJECT_0){if(exit)SetWindowTextW(label,(L"FG worker exited: "+std::to_wstring(exit)).c_str());closeWorker();if(closing)DestroyWindow(launcher);else ShowWindow(launcher,SW_RESTORE);return;}
 const auto last=static_cast<ULONGLONG>(InterlockedCompareExchange64(&shared->heartbeat,0,0));
 LONG phase=InterlockedCompareExchange(&shared->phase,0,0);
 const bool stalled=now-last>(phase<=3||phase==5?12000ULL:2000ULL);
 if((stopAt&&now-stopAt>2000)||stalled){
  // Terminate only the process handle created by this launcher, never the game.
  if(TerminateProcess(child,1)){SetWindowTextW(label,stalled?(L"FG stopped: worker stalled at stage "+std::to_wstring(phase)).c_str():L"FG worker stopped after timeout.");closeWorker();if(closing)DestroyWindow(launcher);else ShowWindow(launcher,SW_RESTORE);}
 }
}
static int childMain(const wchar_t* args){
 unsigned long long hwndValue=0;unsigned long pid=0,parent=0;wchar_t name[128]{};
 if(swscanf_s(args,L"--worker %llu %lu %lu %127ls",&hwndValue,&pid,&parent,name,unsigned(_countof(name)))!=4)return 2;
 mapping=OpenFileMappingW(FILE_MAP_ALL_ACCESS,FALSE,name);if(!mapping)return 3;
 shared=static_cast<SharedStatus*>(MapViewOfFile(mapping,FILE_MAP_ALL_ACCESS,0,0,sizeof(SharedStatus)));if(!shared){CloseHandle(mapping);return 4;}
 HANDLE parentHandle=OpenProcess(SYNCHRONIZE,FALSE,parent);if(!parentHandle)return 5;
 HWND target=reinterpret_cast<HWND>(static_cast<uintptr_t>(hwndValue));DWORD actual=0;GetWindowThreadProcessId(target,&actual);if(actual!=pid)return 6;
 running=true;
 std::atomic<bool> finished{false};
 std::thread watcher([&]{while(!finished){if(WaitForSingleObject(parentHandle,20)==WAIT_OBJECT_0)ExitProcess(7);if(InterlockedCompareExchange(&shared->stop,0,0))running=false;}});
 run({target,pid,L""});finished=true;watcher.join();CloseHandle(parentHandle);UnmapViewOfFile(shared);CloseHandle(mapping);return 0;
}
static LRESULT CALLBACK mainProc(HWND hwnd,UINT m,WPARAM w,LPARAM l){
 switch(m){
 case WM_CREATE:launcher=hwnd;control(hwnd,L"STATIC",L"FG320 | NvFBC PID + CUDA NvOFA + D3D11",0,16,15,510,24,0);
  combo=control(hwnd,L"COMBOBOX",L"",CBS_DROPDOWNLIST|WS_VSCROLL|WS_TABSTOP,16,48,410,250,1);refreshButton=control(hwnd,L"BUTTON",L"Refresh",BS_PUSHBUTTON,438,47,90,27,2);
  control(hwnd,L"STATIC",L"Dynamic target: 320 Hz   |   Extrapolation only",0,16,90,500,24,0);
  startButton=control(hwnd,L"BUTTON",L"Start",BS_PUSHBUTTON,16,122,120,33,3);stopButton=control(hwnd,L"BUTTON",L"Stop / F10",BS_PUSHBUTTON,148,122,120,33,4);
  label=control(hwnd,L"STATIC",L"Select a game window.",0,16,170,510,90,5);buttons(false);refresh();SetTimer(hwnd,1,100,nullptr);if(!RegisterHotKey(hwnd,1,MOD_NOREPEAT,VK_F10))SetWindowTextW(label,L"F10 unavailable. Stop from launcher.");return 0;
 case WM_COMMAND:switch(LOWORD(w)){case 2:refresh();break;case 3:{if(child)break;auto i=SendMessageW(combo,CB_GETCURSEL,0,0);if(i<0||size_t(i)>=targets.size())break;try{launchWorker(targets[size_t(i)]);}catch(const std::exception& e){std::string x=e.what();closeWorker();SetWindowTextW(label,std::wstring(x.begin(),x.end()).c_str());}break;}case 4:requestStop();break;}return 0;
 case WM_HOTKEY:if(w==1)requestStop();return 0;
 case WM_TIMER:monitorWorker();return 0;
 case statusMsg:{std::unique_ptr<std::wstring> s(reinterpret_cast<std::wstring*>(l));SetWindowTextW(label,s->c_str());return 0;}
 case WM_CLOSE:if(child){closing=true;requestStop();}else DestroyWindow(hwnd);return 0;
 case WM_DESTROY:KillTimer(hwnd,1);UnregisterHotKey(hwnd,1);PostQuitMessage(0);return 0;
 }return DefWindowProcW(hwnd,m,w,l);
}
int WINAPI wWinMain(HINSTANCE h,HINSTANCE,LPWSTR args,int show){SetProcessDpiAwarenessContext(DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2);WNDCLASSW c{};c.hInstance=h;c.lpfnWndProc=overlayProc;c.lpszClassName=L"FG320Overlay";c.hCursor=LoadCursor(nullptr,IDC_ARROW);RegisterClassW(&c);if(wcsncmp(args,L"--worker ",9)==0)return childMain(args);c.lpfnWndProc=mainProc;c.lpszClassName=L"FG320Launcher";c.hbrBackground=(HBRUSH)(COLOR_WINDOW+1);RegisterClassW(&c);HWND w=CreateWindowW(c.lpszClassName,L"FG320",WS_OVERLAPPED|WS_CAPTION|WS_SYSMENU|WS_MINIMIZEBOX,CW_USEDEFAULT,CW_USEDEFAULT,565,315,nullptr,nullptr,h,nullptr);if(!w)return 1;ShowWindow(w,show);MSG msg{};while(GetMessageW(&msg,nullptr,0,0)>0){TranslateMessage(&msg);DispatchMessageW(&msg);}return 0;}
