// FG AI v1: experimental learned confidence for motion extrapolation, not a full neural game renderer.
// 1 ms GPU draw target only; unverified until measured on target GPU.
// Capture timestamps are completion proxies, not game simulation timestamps. CS2 raw mouse is optional.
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
static HWND launcher{}, combo{}, label{}, startButton{}, stopButton{}, refreshButton{}, cameraBox{};
// Raw input only while the selected window is foreground. No game injection.
struct MouseEvent {Clock::time_point stamp{}; LONG x{},y{};};
static std::array<MouseEvent,512> mouseEvents{};
static size_t mouseHead=0,mouseCount=0;
static DWORD mouseTarget=0;
static bool cameraEnabled=false;
static void clearMouse(){mouseHead=mouseCount=0;}
static void readMouse(LPARAM l){
 if(!cameraEnabled)return;
 DWORD pid=0;GetWindowThreadProcessId(GetForegroundWindow(),&pid);if(pid!=mouseTarget)return;
 RAWINPUT input{};UINT bytes=sizeof(input);
 if(GetRawInputData(reinterpret_cast<HRAWINPUT>(l),RID_INPUT,&input,&bytes,sizeof(RAWINPUTHEADER))==UINT(-1)||input.header.dwType!=RIM_TYPEMOUSE)return;
 const auto& m=input.data.mouse;if(m.usFlags&MOUSE_MOVE_ABSOLUTE)return;
 if(!m.lLastX&&!m.lLastY)return;
 mouseEvents[mouseHead]={Clock::now(),m.lLastX,m.lLastY};mouseHead=(mouseHead+1)%mouseEvents.size();
 mouseCount=std::min(mouseCount+1,mouseEvents.size());
}
static std::array<float,2> mouseBetween(Clock::time_point a,Clock::time_point b){
 float x=0,y=0;for(size_t i=0;i<mouseCount;i++){const auto& m=mouseEvents[(mouseHead+mouseEvents.size()-1-i)%mouseEvents.size()];if(m.stamp<=a)break;if(m.stamp<=b){x+=float(m.x);y+=float(m.y);}}
 return {x,y};
}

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
 Cuda& cu; Library lib{L"NvFBC64.dll"}; void* obj{}; CUcontext ctx{}; DWORD capacity{},pid{}; std::atomic<uint64_t> grabbed{0};
 using Grab=int(WINAPI*)(void*,FbcGrab*); using Release=int(WINAPI*)(void*);
 Grab grab{};Release release{};
 std::array<Frame,4> slots{};std::mutex mutex;std::atomic<bool> alive{false};std::thread producer;std::string failure;uint64_t seq=0;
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
  f.w=i.width;f.h=i.height;f.pitch=i.pitch;f.stamp=Clock::now();f.id=++seq;grabbed.fetch_add(1,std::memory_order_relaxed);return true;
 }
 void begin(HWND target){
  alive=true;producer=std::thread([this,target]{
   try{ck(cu.setCtx(ctx),"Set capture CUDA context");auto last=Clock::now();
    while(alive&&running){
     if(!IsWindow(target))break;
     DWORD fg=0;GetWindowThreadProcessId(GetForegroundWindow(),&fg);if(fg!=pid){last=Clock::now();Sleep(2);continue;}
     int idx=-1;{std::lock_guard<std::mutex> l(mutex);for(int j=0;j<int(slots.size());j++)if(slots[j].state==0){idx=j;break;}
      if(idx<0)for(int j=0;j<int(slots.size());j++)if(slots[j].state==1&&(idx<0||slots[j].id<slots[idx].id))idx=j;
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
  for(int j=0;j<int(slots.size());j++)if(slots[j].state==1&&(best<0||slots[j].id>slots[best].id))best=j;
  if(best>=0){for(int j=0;j<int(slots.size());j++)if(slots[j].state==1)slots[j].state=0;slots[best].state=3;}return best;
 }
 void put(int i){std::lock_guard<std::mutex> l(mutex);slots[i].state=0;}
 ~Capture(){alive=false;if(producer.joinable())producer.join();if(ctx){cu.setCtx(ctx);for(auto& f:slots)if(f.pixels)cu.free(f.pixels);}if(obj&&release)release(obj);}
};
struct Target{HWND wnd;DWORD pid;std::wstring name;};
static std::vector<Target> targets;
static BOOL CALLBACK enumWin(HWND h,LPARAM){if(!IsWindowVisible(h)||GetWindow(h,GW_OWNER))return TRUE;DWORD pid=0;GetWindowThreadProcessId(h,&pid);if(!pid||pid==GetCurrentProcessId())return TRUE;wchar_t name[256]{};GetWindowTextW(h,name,256);RECT r{};GetClientRect(h,&r);if(!name[0]||r.right<320||r.bottom<200)return TRUE;targets.push_back({h,pid,std::wstring(name)+L" [PID "+std::to_wstring(pid)+L"]"});return TRUE;}
static void refresh(){targets.clear();SendMessageW(combo,CB_RESETCONTENT,0,0);EnumWindows(enumWin,0);for(auto& t:targets)SendMessageW(combo,CB_ADDSTRING,0,(LPARAM)t.name.c_str());if(!targets.empty())SendMessageW(combo,CB_SETCURSEL,0,0);}
static LRESULT CALLBACK overlayProc(HWND h,UINT m,WPARAM w,LPARAM l){if(m==WM_INPUT)readMouse(l);if(m==WM_NCHITTEST)return HTTRANSPARENT;if(m==WM_MOUSEACTIVATE)return MA_NOACTIVATE;if(m==WM_ERASEBKGND)return 1;return DefWindowProcW(h,m,w,l);}
static const char* shader=R"(
Texture2D<float4> Color:register(t0);
Texture2D<int2> Motion:register(t1);
SamplerState smp:register(s0);
cbuffer Params:register(b0){float2 invSize;float alpha;float camera;float2 priorTurn;float2 newTurn;};
struct V{float4 pos:SV_POSITION;float2 uv:TEXCOORD0;};
V vs(uint id:SV_VertexID){V v;v.uv=float2((id<<1)&2,id&2);v.pos=float4(v.uv*float2(2,-2)+float2(-1,1),0,1);return v;}
float2 flow(float2 uv){uint w,h;Motion.GetDimensions(w,h);float2 q=uv*float2(w,h)-0.5;int2 p=int2(floor(q));float2 f=frac(q);int2 lim=int2(w,h)-1;float2 a=Motion.Load(int3(clamp(p,int2(0,0),lim),0));float2 b=Motion.Load(int3(clamp(p+int2(1,0),int2(0,0),lim),0));float2 c=Motion.Load(int3(clamp(p+int2(0,1),int2(0,0),lim),0));float2 d=Motion.Load(int3(clamp(p+1,int2(0,0),lim),0));return lerp(lerp(a,b,f.x),lerp(c,d,f.x),f.y)*invSize/32.0;}
// Tiny MLP trained on synthetic motion corruption, not on game footage.
// Confidence only: no claim of semantic world-state inference.
float confidence(float3 x){
 float h0=max(0.0,dot(x,float3(-1.5917761,0.3768152,-0.0400772))+(0.5888508));
 float h1=max(0.0,dot(x,float3(-0.9239418,0.3121590,-0.0611350))+(0.3355669));
 float h2=max(0.0,dot(x,float3(1.5624221,0.3457525,0.5070311))+(-0.0141891));
 float h3=max(0.0,dot(x,float3(0.2284300,-0.1446379,-0.0187376))+(0.0976271));
 return 1.0/(1.0+exp(-(1.7457814+(1.6570332)*h0+(0.9449058)*h1+(-1.3787372)*h2+(-0.0869617)*h3)));
}
// CS2 default yaw/pitch 0.022 deg/count at sensitivity 1.5, 90 degree
// horizontal FOV at 4:3, 106.26 at 16:9. Approximate perspective warp.
float2 cameraOffset(float2 uv,float2 turn){
 float aspect=invSize.y/invSize.x;
 float2 focal=float2(aspect*0.75,0.75);
 float2 p=(uv-0.5)*2.0*focal;
 float2 d=float2(turn.x*(1+p.x*p.x)-turn.y*p.x*p.y,turn.y*(1+p.y*p.y)-turn.x*p.x*p.y);
 return d/(2.0*focal);
}
float4 ps(V v):SV_Target{
 float3 base=Color.SampleLevel(smp,v.uv,0).rgb;
 if(alpha<=0)return float4(base,1);
 float2 a=flow(v.uv);
 float2 q=v.uv+alpha*a;
 float2 b=flow(saturate(q));
 float3 features=float3(saturate(length((a-b)/invSize)/12.0),saturate(length(b/invSize)/40.0),saturate(alpha/1.5));
 float conf=confidence(features);
 float2 cameraDelta=0;
 if(camera>0.5){
  float2 old=cameraOffset(v.uv,priorTurn);
  float2 fresh=cameraOffset(v.uv,newTurn);
  // Replace the estimated historic camera component, not add it twice.
  b-=old;
  cameraDelta=fresh;
 }
 q=v.uv+cameraDelta+alpha*b*conf;
 float2 e=min(q,1-q);
 float valid=saturate(min(e.x/invSize.x,e.y/invSize.y));
 return float4(lerp(base,Color.SampleLevel(smp,saturate(q),0).rgb,valid),1);
}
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
 struct GpuSample {ComPtr<ID3D11Query> disjoint,begin,end;bool pending=false;};
 std::array<GpuSample,8> gpuSamples{};
 unsigned gpuCursor=0,gpuDraws=0,gpuN=0;
 double gpuSum=0,gpuMax=0;
 void pollGpu(){
  for(auto& s:gpuSamples){if(!s.pending)continue;
   D3D11_QUERY_DATA_TIMESTAMP_DISJOINT d{};UINT64 a=0,b=0;
   HRESULT x=dc->GetData(s.disjoint.Get(),&d,sizeof d,D3D11_ASYNC_GETDATA_DONOTFLUSH);
   HRESULT y=dc->GetData(s.begin.Get(),&a,sizeof a,D3D11_ASYNC_GETDATA_DONOTFLUSH);
   HRESULT z=dc->GetData(s.end.Get(),&b,sizeof b,D3D11_ASYNC_GETDATA_DONOTFLUSH);
   if(FAILED(x)||FAILED(y)||FAILED(z))err("GPU timing query");
   if(x==S_OK&&y==S_OK&&z==S_OK){s.pending=false;if(!d.Disjoint&&d.Frequency&&b>=a){double ms=1000.0*double(b-a)/double(d.Frequency);gpuSum+=ms;gpuMax=std::max(gpuMax,ms);++gpuN;}}
  }
 }
 std::wstring gpuReport(){
  if(!gpuN)return L"GPU prediction draw: no timing yet";
  wchar_t buf[128]{};swprintf_s(buf,L"GPU draw avg %.3f ms | max %.3f ms",gpuSum/gpuN,gpuMax);
  gpuSum=gpuMax=0;gpuN=0;return buf;
 }
 explicit Presenter(Cuda& c):cu(c){}
 void init(const Target& t){
  MONITORINFOEXW mi{};mi.cbSize=sizeof mi;if(!GetMonitorInfoW(MonitorFromWindow(t.wnd,MONITOR_DEFAULTTONEAREST),reinterpret_cast<MONITORINFO*>(&mi)))err("Monitor info");
  DEVMODEW dm{};dm.dmSize=sizeof dm;if(!EnumDisplaySettingsW(mi.szDevice,ENUM_CURRENT_SETTINGS,&dm)||dm.dmDisplayFrequency<319||dm.dmDisplayFrequency>321)err("Set monitor to 320 Hz first");
  width=mi.rcMonitor.right-mi.rcMonitor.left;height=mi.rcMonitor.bottom-mi.rcMonitor.top;
  hwnd=CreateWindowExW(WS_EX_TOPMOST|WS_EX_NOACTIVATE|WS_EX_TRANSPARENT|WS_EX_LAYERED|WS_EX_TOOLWINDOW,L"FG320Overlay",L"FG320 output",WS_POPUP,mi.rcMonitor.left,mi.rcMonitor.top,width,height,nullptr,nullptr,GetModuleHandleW(nullptr),nullptr);
  if(!hwnd)err("Create output window",GetLastError());
  if(cameraEnabled){mouseTarget=t.pid;RAWINPUTDEVICE rid{1,2,RIDEV_INPUTSINK,hwnd};if(!RegisterRawInputDevices(&rid,1,sizeof rid))err("Raw mouse registration",GetLastError());}if(!SetLayeredWindowAttributes(hwnd,0,255,LWA_ALPHA))err("Click-through layered overlay",GetLastError());if(!SetWindowDisplayAffinity(hwnd,WDA_EXCLUDEFROMCAPTURE))err("Presenter capture exclusion",GetLastError());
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
  D3D11_SAMPLER_DESC ss{};ss.Filter=D3D11_FILTER_MIN_MAG_MIP_LINEAR;ss.AddressU=ss.AddressV=ss.AddressW=D3D11_TEXTURE_ADDRESS_CLAMP;ss.MaxLOD=D3D11_FLOAT32_MAX;ss.ComparisonFunc=D3D11_COMPARISON_NEVER;hr(dev->CreateSamplerState(&ss,&sampler),"Sampler");D3D11_BUFFER_DESC cb{};cb.ByteWidth=32;cb.Usage=D3D11_USAGE_DEFAULT;cb.BindFlags=D3D11_BIND_CONSTANT_BUFFER;hr(dev->CreateBuffer(&cb,nullptr,&params),"Shader constants");
  for(auto& sample:gpuSamples){D3D11_QUERY_DESC q{D3D11_QUERY_TIMESTAMP_DISJOINT,0};hr(dev->CreateQuery(&q,&sample.disjoint),"GPU timer disjoint");q.Query=D3D11_QUERY_TIMESTAMP;hr(dev->CreateQuery(&q,&sample.begin),"GPU timer begin");hr(dev->CreateQuery(&q,&sample.end),"GPU timer end");}
 }
 void show(bool yes){if(yes==visible)return;visible=yes;if(yes)SetWindowPos(hwnd,HWND_TOPMOST,0,0,0,0,SWP_NOMOVE|SWP_NOSIZE|SWP_NOACTIVATE|SWP_SHOWWINDOW);else ShowWindow(hwnd,SW_HIDE);}
 void pump(){MSG m{};while(PeekMessageW(&m,nullptr,0,0,PM_REMOVE)){TranslateMessage(&m);DispatchMessageW(&m);}}
 bool ready(){if(!permit)permit=WaitForSingleObject(waitable,0)==WAIT_OBJECT_0;return permit;}
 bool draw(Texture& color,Texture* motion,UINT w,UINT h,float alpha,const std::array<float,2>& prior,const std::array<float,2>& fresh){
  auto angle=[](float x){return std::clamp(x*0.00057595865f,-0.14f,0.14f);};
  const float c[8]={1.f/w,1.f/h,alpha,cameraEnabled?1.f:0.f,angle(prior[0]),angle(prior[1]),angle(fresh[0]),angle(fresh[1])};dc->UpdateSubresource(params.Get(),0,nullptr,c,0,0);
  auto target=rtv.Get();dc->OMSetRenderTargets(1,&target,nullptr);D3D11_VIEWPORT vp{0,0,float(width),float(height),0,1};dc->RSSetViewports(1,&vp);dc->IASetPrimitiveTopology(D3D11_PRIMITIVE_TOPOLOGY_TRIANGLELIST);
  dc->VSSetShader(vs.Get(),nullptr,0);dc->PSSetShader(ps.Get(),nullptr,0);ID3D11ShaderResourceView* sr[2]={color.srv.Get(),motion?motion->srv.Get():nullptr};dc->PSSetShaderResources(0,2,sr);auto s=sampler.Get();dc->PSSetSamplers(0,1,&s);auto b=params.Get();dc->PSSetConstantBuffers(0,1,&b);
  GpuSample* sample=nullptr;
  if(alpha>0&&++gpuDraws%8==0){auto& q=gpuSamples[gpuCursor++%gpuSamples.size()];if(!q.pending){sample=&q;dc->Begin(q.disjoint.Get());dc->End(q.begin.Get());}}
  dc->Draw(3,0);
  if(sample){dc->End(sample->end.Get());dc->End(sample->disjoint.Get());sample->pending=true;}
  ID3D11ShaderResourceView* none[2]={};dc->PSSetShaderResources(0,2,none);HRESULT result=swap->Present(0,DXGI_PRESENT_ALLOW_TEARING|DXGI_PRESENT_DO_NOT_WAIT);if(result==DXGI_ERROR_WAS_STILL_DRAWING)return false;hr(result,"Present");if(result!=S_OK)return false;permit=false;return true;
 }
 ~Presenter(){if(dc){dc->ClearState();dc->Flush();}if(waitable)CloseHandle(waitable);swap.Reset();if(hwnd)DestroyWindow(hwnd);}
};
struct Flow{
 Cuda& cu;Library lib{L"nvofapi64.dll"};NV_OF_CUDA_API_FUNCTION_LIST api{};NvOFHandle handle{};std::array<NvOFGPUBufferHandle,2> inputs{};NvOFGPUBufferHandle output{};
 CUstream in{},out{};CUevent complete{};UINT w{},h{},fw{},fh{};int prev=-1;uint64_t stagedId=0;Clock::time_point stagedTime{};
 explicit Flow(Cuda& c):cu(c){}
 void init(CUcontext ctx,UINT x,UINT y){
  w=x;h=y;fw=(x+3)/4;fh=(y+3)/4;ofck(lib.get<decltype(&NvOFAPICreateInstanceCuda)>("NvOFAPICreateInstanceCuda")(NV_OF_API_VERSION,&api),"NvOFA API");
  ofck(api.nvCreateOpticalFlowCuda(ctx,&handle),"NvOFA CUDA context");NV_OF_INIT_PARAMS p{};p.width=w;p.height=h;p.outGridSize=NV_OF_OUTPUT_VECTOR_GRID_SIZE_4;p.mode=NV_OF_MODE_OPTICALFLOW;p.perfLevel=NV_OF_PERF_LEVEL_FAST;ofck(api.nvOFInit(handle,&p),"NvOFA native FAST 4x4");
  ck(cu.stream(&in,CU_STREAM_NON_BLOCKING),"Upload stream");ck(cu.stream(&out,CU_STREAM_NON_BLOCKING),"Flow stream");ck(cu.event(&complete,CU_EVENT_DISABLE_TIMING),"Flow event");ofck(api.nvOFSetIOCudaStreams(handle,in,out),"NvOFA streams");
  NV_OF_BUFFER_DESCRIPTOR b{};b.width=w;b.height=h;b.bufferUsage=NV_OF_BUFFER_USAGE_INPUT;b.bufferFormat=NV_OF_BUFFER_FORMAT_ABGR8;for(auto& v:inputs)ofck(api.nvOFCreateGPUBufferCuda(handle,&b,NV_OF_CUDA_BUFFER_TYPE_CUDEVICEPTR,&v),"NvOFA input");
  b.width=fw;b.height=fh;b.bufferUsage=NV_OF_BUFFER_USAGE_OUTPUT;b.bufferFormat=NV_OF_BUFFER_FORMAT_SHORT2;ofck(api.nvOFCreateGPUBufferCuda(handle,&b,NV_OF_CUDA_BUFFER_TYPE_CUDEVICEPTR,&output),"NvOFA vectors");
 }
 size_t pitch(NvOFGPUBufferHandle b){NV_OF_CUDA_BUFFER_STRIDE_INFO s{};ofck(api.nvOFGPUBufferGetStrideInfo(b,&s),"NvOFA stride");if(!s.numPlanes)err("NvOFA empty stride");return s.strideInfo[0].strideXInBytes;}
 // Called only by the independent GPU processing worker.
 // Publish the color before submitting optical flow, allowing real-frame
 // presentation while the exact matching motion field is still in flight.
 int stage(const Frame& f,Texture& color){
  int next=prev<0?0:1-prev;
  color.upload(f.pixels,size_t(f.pitch)*4,size_t(w)*4,h,in);
  CUDA_MEMCPY2D c{};c.srcMemoryType=CU_MEMORYTYPE_DEVICE;c.srcDevice=f.pixels;c.srcPitch=size_t(f.pitch)*4;c.dstMemoryType=CU_MEMORYTYPE_DEVICE;c.dstDevice=api.nvOFGPUBufferGetCUdeviceptr(inputs[next]);c.dstPitch=pitch(inputs[next]);c.WidthInBytes=size_t(w)*4;c.Height=h;
  ck(cu.copy(&c,in),"NvOFA input GPU transfer");
  ck(cu.sync(in),"Finish GPU source transfer");
  return next;
 }
 double calculate(const Frame& f,int next,Texture& motion){
  double dt=prev<0?0:std::chrono::duration<double>(f.stamp-stagedTime).count();
  if(dt>0.0005&&dt<0.100){
   NV_OF_EXECUTE_INPUT_PARAMS i{};i.inputFrame=inputs[next];i.referenceFrame=inputs[prev];i.disableTemporalHints=(stagedId+1==f.id)?NV_OF_FALSE:NV_OF_TRUE;
   NV_OF_EXECUTE_OUTPUT_PARAMS o{};o.outputBuffer=output;
   ofck(api.nvOFExecute(handle,&i,&o),"NvOFA backward flow");
   motion.upload(api.nvOFGPUBufferGetCUdeviceptr(output),pitch(output),size_t(fw)*4,fh,out);
   ck(cu.sync(out),"Finish exact-pair flow transfer");
  }else dt=0;
  prev=next;stagedId=f.id;stagedTime=f.stamp;return dt;
 }
 ~Flow(){if(in)cu.sync(in);if(out)cu.sync(out);if(handle){for(auto b:inputs)if(b)api.nvOFDestroyGPUBufferCuda(b);if(output)api.nvOFDestroyGPUBufferCuda(output);api.nvOFDestroy(handle);}if(complete)cu.endEvent(complete);if(in)cu.endStream(in);if(out)cu.endStream(out);}
};
struct HiResTimer {
 HANDLE timer=CreateWaitableTimerExW(nullptr,nullptr,0x00000002,TIMER_ALL_ACCESS);
 HiResTimer(){if(!timer)err("High resolution timer unavailable",GetLastError());}
 void wait(){LARGE_INTEGER d{};d.QuadPart=-4000;if(!SetWaitableTimer(timer,&d,0,nullptr,nullptr,FALSE))err("Set high resolution timer",GetLastError());WaitForSingleObject(timer,INFINITE);}
 ~HiResTimer(){if(timer)CloseHandle(timer);}
};
// A bounded pool, not a frame queue. The worker owns all CUDA operations.
// Only the presentation thread uses the D3D11 immediate context.
// A surface is reused only after both its worker and D3D11 retirement finish.
struct Surface {
 enum State {Free,Writing,Ready,Current,Retired};
 State state=Free;
 bool busy=false,motionReady=false,gpuDone=false;
 std::unique_ptr<Texture> color,motion;
 ComPtr<ID3D11Query> retired;
 UINT w=0,h=0;
 uint64_t id=0;
 Clock::time_point stamp{};
 double pairPeriod=0;
};
struct Snapshot {
 int slot=-1;Texture* color=nullptr;Texture* motion=nullptr;
 UINT w=0,h=0;uint64_t id=0;Clock::time_point stamp{};double pairPeriod=0;
};
struct Pipeline{
 Cuda& cu;Capture& cap;Presenter& pr;
 std::array<Surface,5> pool{};
 std::mutex lock;std::thread thread;std::atomic<bool> alive{false};
 std::atomic<uint64_t> colorsReady{0},flowsReady{0},poolDrops{0};
 std::string failure;
 Pipeline(Cuda& c,Capture& capture,Presenter& presenter):cu(c),cap(capture),pr(presenter){}
 void initPool(UINT w,UINT h){
  for(auto& x:pool){
   x.color=std::make_unique<Texture>(cu);x.color->init(pr.dev.Get(),w,h,DXGI_FORMAT_B8G8R8A8_UNORM);
   x.motion=std::make_unique<Texture>(cu);x.motion->init(pr.dev.Get(),(w+3)/4,(h+3)/4,DXGI_FORMAT_R16G16_SINT);
   D3D11_QUERY_DESC d{};d.Query=D3D11_QUERY_EVENT;hr(pr.dev->CreateQuery(&d,&x.retired),"Create GPU retirement query");
   x.w=w;x.h=h;
  }
 }
 int acquire(){
  std::lock_guard<std::mutex> g(lock);int best=-1;
  for(int i=0;i<int(pool.size());++i)if(pool[i].state==Surface::Free){best=i;break;}
  if(best<0)for(int i=0;i<int(pool.size());++i)if(pool[i].state==Surface::Ready&&!pool[i].busy&&(best<0||pool[i].id<pool[best].id))best=i;
  if(best>=0){auto& x=pool[best];x.state=Surface::Writing;x.busy=true;x.motionReady=false;x.gpuDone=false;x.pairPeriod=0;}
  return best;
 }
 void begin(){
  alive=true;thread=std::thread([this]{
   try{
    ck(cu.setCtx(cap.ctx),"Set processing CUDA context");
    {
     std::unique_ptr<Flow> flow;UINT w=0,h=0;
     while(alive&&running){
      int raw=cap.take();
      if(raw<0){if(!cap.alive)err("NvFBC capture stopped");Sleep(0);continue;}
      Frame f=cap.slots[raw];
      if(!flow){w=f.w;h=f.h;initPool(w,h);flow=std::make_unique<Flow>(cu);flow->init(cap.ctx,w,h);}
      if(f.w!=w||f.h!=h){cap.put(raw);err("Native capture size changed; restart FG");}
      int idx=acquire();
      if(idx<0){cap.put(raw);++poolDrops;Sleep(0);continue;}
      auto& x=pool[idx];
      int next=flow->stage(f,*x.color);
      cap.put(raw);
      {
       std::lock_guard<std::mutex> g(lock);
       x.id=f.id;x.stamp=f.stamp;x.state=Surface::Ready;
       ++colorsReady;
      }
      double dt=flow->calculate(f,next,*x.motion);
      {
       std::lock_guard<std::mutex> g(lock);
       x.pairPeriod=dt;x.motionReady=dt>0;x.busy=false;
       if(x.motionReady)++flowsReady;
       if(x.state==Surface::Retired&&x.gpuDone)x.state=Surface::Free;
      }
     }
    }
   }catch(const std::exception& e){std::lock_guard<std::mutex> g(lock);failure=e.what();}
   cu.setCtx(nullptr);alive=false;
  });
 }
 // Called only by presenter. Query completion never flushes or waits for GPU.
 void collect(){
  for(auto& x:pool){
   {std::lock_guard<std::mutex> g(lock);if(x.state!=Surface::Retired||x.gpuDone)continue;}
   BOOL done=FALSE;HRESULT h=pr.dc->GetData(x.retired.Get(),&done,sizeof(done),D3D11_ASYNC_GETDATA_DONOTFLUSH);
   hr(h,"GPU retirement query");
   if(h==S_OK&&done){std::lock_guard<std::mutex> g(lock);x.gpuDone=true;if(!x.busy)x.state=Surface::Free;}
  }
 }
 void retireLocked(int i){
  if(i<0)return;
  auto& x=pool[i];x.state=Surface::Retired;x.gpuDone=false;
  pr.dc->End(x.retired.Get());
 }
 void releaseCurrent(int& current){
  std::lock_guard<std::mutex> g(lock);retireLocked(current);current=-1;
 }
 Snapshot latest(int& current,Clock::time_point notBefore){
  std::lock_guard<std::mutex> g(lock);
  if(!failure.empty())throw std::runtime_error(failure);
  int best=-1;
  for(int i=0;i<int(pool.size());++i){
   auto& x=pool[i];
   if(x.state!=Surface::Ready)continue;
   if(x.stamp<notBefore|| (current>=0&&x.id<=pool[current].id)){
    // Not sampled by D3D; don't need a retirement query, but preserve worker ownership.
    if(!x.busy)x.state=Surface::Free;
    continue;
   }
   if(best<0||x.id>pool[best].id)best=i;
  }
  if(best>=0){
   retireLocked(current);
   current=best;pool[best].state=Surface::Current;
   for(int i=0;i<int(pool.size());++i)if(i!=best&&pool[i].state==Surface::Ready&&!pool[i].busy&&pool[i].id<pool[best].id)pool[i].state=Surface::Free;
  }
  if(current<0)return {};
  auto& x=pool[current];
  return {current,x.color.get(),x.motionReady?x.motion.get():nullptr,x.w,x.h,x.id,x.stamp,x.pairPeriod};
 }
 ~Pipeline(){
  pr.show(false);beat(8);alive=false;if(thread.joinable())thread.join();
  pr.dc->ClearState();pr.dc->Flush();
  // Unregistration performs the required interop cleanup on the owning CUDA context.
 }
};
static void run(Target target){
 try{
  beat(1);status(L"Switch to the selected game. F10 stops FG.");
  while(running){beat(1);DWORD p=0;GetWindowThreadProcessId(GetForegroundWindow(),&p);if(p==target.pid)break;if(!IsWindow(target.wnd))err("Selected window closed");Sleep(5);}
  if(running){
   beat(2);Cuda cu;Capture cap(cu);cap.init(target.pid);beat(3);Presenter pr(cu);pr.init(target);cap.begin(target.wnd);
   Pipeline pipe(cu,cap,pr);pipe.begin();
   int current=-1;uint64_t shown=0;
   HiResTimer pacingTimer;constexpr auto period=std::chrono::nanoseconds(3125000);
   auto start=Clock::now(),deadline=start+period,report=start;
   auto lastSource=start,lastPresent=start,focusStart=start;
   uint64_t lastId=0,oldCap=0,oldColors=0,oldFlows=0,oldPoolDrops=0;
   unsigned real=0,pred=0,missFlow=0,missDxgi=0,missLate=0;
   bool focusBefore=false,submitted=false,hadWork=false,started=false;
   while(running&&IsWindow(target.wnd)){
    beat(4);pr.pump();pr.pollGpu();pipe.collect();
    DWORD fg=0;GetWindowThreadProcessId(GetForegroundWindow(),&fg);
    bool focus=fg==target.pid&&!IsIconic(target.wnd);
    if(!focus){
     if(focusBefore){pr.show(false);pipe.releaseCurrent(current);}
     focusBefore=false;started=false;clearMouse();Sleep(2);continue;
    }
    if(!focusBefore){
     start=Clock::now();deadline=start+period;focusStart=start-std::chrono::milliseconds(5);
     lastSource=lastPresent=report=start;focusBefore=true;shown=lastId=0;submitted=hadWork=false;
     real=pred=missFlow=missDxgi=missLate=0;
     oldCap=cap.grabbed.load();oldColors=pipe.colorsReady.load();oldFlows=pipe.flowsReady.load();oldPoolDrops=pipe.poolDrops.load();
    }
    Snapshot f=pipe.latest(current,focusStart);
    if(!pipe.alive){pipe.latest(current,focusStart);err("GPU processing worker stopped");}
    if(f.id&&f.id!=lastId){lastId=f.id;lastSource=Clock::now();}
    auto now=Clock::now();
    if(!started&&f.color){
     // Start a fresh cadence when the first real GPU surface is ready.
     started=true;deadline=now+period;lastPresent=report=now;
     real=pred=missFlow=missDxgi=missLate=0;submitted=hadWork=false;
     pr.show(true);status(L"NvFBC + learned prediction | Dynamic 320");
    }
    if(started&&now>=deadline){
     auto skipped=(now-deadline)/period;
     if(!submitted){if(hadWork)++missDxgi;else ++missFlow;}
     missLate+=static_cast<unsigned>(skipped);
     deadline+=period*(skipped+1);submitted=false;hadWork=false;
    }
    if(started&&!submitted&&f.color){
     const bool isReal=shown!=f.id;
     const double age=std::chrono::duration<double>(now-f.stamp).count();
     const double alpha=f.pairPeriod>0?age/f.pairPeriod:0;
     // Allow modest source jitter without unlimited extrapolation.
     const bool canPredict=!isReal&&f.motion&&alpha>0&&alpha<=1.5&&age<=0.030;
     if(isReal||canPredict){
      hadWork=true;
      // The whole 3.125ms slot is available; don't drop it just because
      // the DXGI signal or exact matching flow arrived after its first check.
      if(pr.ready()){
       beat(7);
       std::array<float,2> prior{},fresh{};
       if(cameraEnabled&&!isReal){
        auto pair=std::chrono::duration_cast<Clock::duration>(std::chrono::duration<double>(f.pairPeriod));
        prior=mouseBetween(f.stamp-pair,f.stamp);
        fresh=mouseBetween(f.stamp,Clock::now());
       }
       if(pr.draw(*f.color,isReal?nullptr:f.motion,f.w,f.h,isReal?0.f:float(alpha),prior,fresh)){
        submitted=true;lastPresent=Clock::now();
        if(isReal){shown=f.id;++real;}else ++pred;
       }
      }
     }
    }
    now=Clock::now();
    if(now-focusStart>std::chrono::seconds(12)&&now-lastSource>std::chrono::milliseconds(300)){pr.show(false);err("NvFBC/processing source stalled; overlay removed");}
    if(started&&now-lastSource>std::chrono::milliseconds(300)){pr.show(false);err("Fresh source stalled; overlay removed");}
    if(pr.visible&&now-lastPresent>std::chrono::milliseconds(300)){pr.show(false);err("Presentation stalled; overlay removed");}
    if(started&&now-report>=std::chrono::seconds(1)){
     double sec=std::chrono::duration<double>(now-report).count();
     auto c=cap.grabbed.load(),co=pipe.colorsReady.load(),fl=pipe.flowsReady.load(),pd=pipe.poolDrops.load();
     auto rate=[sec](uint64_t n){return std::to_wstring(int(n/sec));};
     status(L"Submitted/s: "+rate(real)+L" real + "+rate(pred)+L" predicted | misses: flow "+rate(missFlow)+L", DXGI "+rate(missDxgi)+L", timing "+rate(missLate)+L"\nCapture "+rate(c-oldCap)+L" | GPU color "+rate(co-oldColors)+L" | flow "+rate(fl-oldFlows)+L" | pool drops "+rate(pd-oldPoolDrops)+L"\n"+pr.gpuReport()+L" | F10 stops");
     oldCap=c;oldColors=co;oldFlows=fl;oldPoolDrops=pd;
     real=pred=missFlow=missDxgi=missLate=0;report=now;
    }
    auto left=deadline-Clock::now();
    if(!started||submitted||left>std::chrono::microseconds(800))pacingTimer.wait();else SwitchToThread();
   }
   pr.show(false);beat(8);pipe.alive=false;if(pipe.thread.joinable())pipe.thread.join();
   cap.alive=false;if(cap.producer.joinable())cap.producer.join();
  }
  status(L"Stopped. Select a game and Start.");
 }catch(const std::exception& e){std::string s=e.what();status(L"FG error: "+std::wstring(s.begin(),s.end()));}
 running=false;
}
static HWND control(HWND parent,const wchar_t* cls,const wchar_t* txt,DWORD style,int x,int y,int w,int h,int id){HWND c=CreateWindowW(cls,txt,WS_CHILD|WS_VISIBLE|style,x,y,w,h,parent,reinterpret_cast<HMENU>(static_cast<INT_PTR>(id)),GetModuleHandleW(nullptr),nullptr);SendMessageW(c,WM_SETFONT,(WPARAM)GetStockObject(DEFAULT_GUI_FONT),TRUE);return c;}
static void buttons(bool active){EnableWindow(startButton,!active);EnableWindow(refreshButton,!active);EnableWindow(combo,!active);EnableWindow(cameraBox,!active);EnableWindow(stopButton,active);}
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
 std::wstring cmd=L"\""+std::wstring(exe)+L"\" --worker "+std::to_wstring(reinterpret_cast<uintptr_t>(t.wnd))+L" "+std::to_wstring(t.pid)+L" "+std::to_wstring(GetCurrentProcessId())+L" "+name+L" "+(SendMessageW(cameraBox,BM_GETCHECK,0,0)==BST_CHECKED?L"1":L"0");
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
 unsigned long long hwndValue=0;unsigned long pid=0,parent=0;unsigned int camera=0;wchar_t name[128]{};
 if(swscanf_s(args,L"--worker %llu %lu %lu %127ls %u",&hwndValue,&pid,&parent,name,unsigned(_countof(name)),&camera)!=5)return 2;
 mapping=OpenFileMappingW(FILE_MAP_ALL_ACCESS,FALSE,name);if(!mapping)return 3;
 shared=static_cast<SharedStatus*>(MapViewOfFile(mapping,FILE_MAP_ALL_ACCESS,0,0,sizeof(SharedStatus)));if(!shared){CloseHandle(mapping);return 4;}
 HANDLE parentHandle=OpenProcess(SYNCHRONIZE,FALSE,parent);if(!parentHandle)return 5;
 HWND target=reinterpret_cast<HWND>(static_cast<uintptr_t>(hwndValue));DWORD actual=0;GetWindowThreadProcessId(target,&actual);if(actual!=pid)return 6;
 cameraEnabled=camera!=0;running=true;
 std::atomic<bool> finished{false};
 std::thread watcher([&]{while(!finished){if(WaitForSingleObject(parentHandle,20)==WAIT_OBJECT_0)ExitProcess(7);if(InterlockedCompareExchange(&shared->stop,0,0))running=false;}});
 run({target,pid,L""});finished=true;watcher.join();CloseHandle(parentHandle);UnmapViewOfFile(shared);CloseHandle(mapping);return 0;
}
static LRESULT CALLBACK mainProc(HWND hwnd,UINT m,WPARAM w,LPARAM l){
 switch(m){
 case WM_CREATE:launcher=hwnd;control(hwnd,L"STATIC",L"FG AI | NvFBC + learned extrapolation",0,16,15,510,24,0);
  combo=control(hwnd,L"COMBOBOX",L"",CBS_DROPDOWNLIST|WS_VSCROLL|WS_TABSTOP,16,48,410,250,1);refreshButton=control(hwnd,L"BUTTON",L"Refresh",BS_PUSHBUTTON,438,47,90,27,2);
  control(hwnd,L"STATIC",L"Dynamic target: 320 Hz   |   Extrapolation only",0,16,90,500,24,0);
  cameraBox=control(hwnd,L"BUTTON",L"CS2 raw mouse prediction (sens 1.5, default yaw/pitch)",BS_AUTOCHECKBOX|WS_TABSTOP,16,118,510,24,6);
  startButton=control(hwnd,L"BUTTON",L"Start",BS_PUSHBUTTON,16,149,120,33,3);stopButton=control(hwnd,L"BUTTON",L"Stop / F10",BS_PUSHBUTTON,148,149,120,33,4);
  label=control(hwnd,L"STATIC",L"Select a game window.",0,16,195,510,110,5);buttons(false);refresh();SetTimer(hwnd,1,100,nullptr);if(!RegisterHotKey(hwnd,1,MOD_NOREPEAT,VK_F10))SetWindowTextW(label,L"F10 unavailable. Stop from launcher.");return 0;
 case WM_COMMAND:switch(LOWORD(w)){case 2:refresh();break;case 3:{if(child)break;auto i=SendMessageW(combo,CB_GETCURSEL,0,0);if(i<0||size_t(i)>=targets.size())break;try{launchWorker(targets[size_t(i)]);}catch(const std::exception& e){std::string x=e.what();closeWorker();SetWindowTextW(label,std::wstring(x.begin(),x.end()).c_str());}break;}case 4:requestStop();break;}return 0;
 case WM_HOTKEY:if(w==1)requestStop();return 0;
 case WM_TIMER:monitorWorker();return 0;
 case statusMsg:{std::unique_ptr<std::wstring> s(reinterpret_cast<std::wstring*>(l));SetWindowTextW(label,s->c_str());return 0;}
 case WM_CLOSE:if(child){closing=true;requestStop();}else DestroyWindow(hwnd);return 0;
 case WM_DESTROY:KillTimer(hwnd,1);UnregisterHotKey(hwnd,1);PostQuitMessage(0);return 0;
 }return DefWindowProcW(hwnd,m,w,l);
}
int WINAPI wWinMain(HINSTANCE h,HINSTANCE,LPWSTR args,int show){SetProcessDpiAwarenessContext(DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2);WNDCLASSW c{};c.hInstance=h;c.lpfnWndProc=overlayProc;c.lpszClassName=L"FG320Overlay";c.hCursor=LoadCursor(nullptr,IDC_ARROW);RegisterClassW(&c);if(wcsncmp(args,L"--worker ",9)==0)return childMain(args);c.lpfnWndProc=mainProc;c.lpszClassName=L"FG320Launcher";c.hbrBackground=(HBRUSH)(COLOR_WINDOW+1);RegisterClassW(&c);HWND w=CreateWindowW(c.lpszClassName,L"FG AI",WS_OVERLAPPED|WS_CAPTION|WS_SYSMENU|WS_MINIMIZEBOX,CW_USEDEFAULT,CW_USEDEFAULT,565,365,nullptr,nullptr,h,nullptr);if(!w)return 1;ShowWindow(w,show);MSG msg{};while(GetMessageW(&msg,nullptr,0,0)>0){TranslateMessage(&msg);DispatchMessageW(&msg);}return 0;}
