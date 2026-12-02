#define WIN32_LEAN_AND_MEAN
#define NOMINMAX
#define _WIN32_WINNT 0x0A00
#include <windows.h>
#include <dwmapi.h>
#include <d3d11_4.h>
#include <dxgi1_6.h>
#include <d3dcompiler.h>
#include <winrt/Windows.Foundation.h>
#include <winrt/Windows.Graphics.Capture.h>
#include <winrt/Windows.Graphics.DirectX.Direct3D11.h>
#include <windows.graphics.capture.interop.h>
#include <windows.graphics.directx.direct3d11.interop.h>
#include <atomic>
#include <thread>
#include <chrono>
#include <algorithm>
#include <cmath>
#include <string>
#include <vector>
#include <memory>
#include <cstring>
#include <cwchar>
#include <stdexcept>
#include <sstream>
#include <iomanip>
using namespace winrt;
using namespace winrt::Windows::Graphics::Capture;
using namespace winrt::Windows::Graphics::DirectX;
using namespace winrt::Windows::Graphics::DirectX::Direct3D11;
using Clock=std::chrono::steady_clock;
using namespace std::chrono_literals;
static HWND panel, combo, statusBox, hzBox, cameraBox, gainBox, startButton;
static std::vector<HWND> targets;
static std::atomic<bool> stopping{false}, active{false};
static std::atomic<long long> mx{0},my{0};
static std::thread worker;
static constexpr UINT WM_STATUS=WM_APP+1, WM_DONE=WM_APP+2;
static void status(const std::wstring& s){auto p=std::make_unique<std::wstring>(s); if(PostMessageW(panel,WM_STATUS,0,reinterpret_cast<LPARAM>(p.get())))p.release();}
static void ck(HRESULT hr){winrt::check_hresult(hr);}
static double ms(Clock::duration d){return std::chrono::duration<double,std::milli>(d).count();}
static RECT bounds(HWND w){RECT r{}; if(FAILED(DwmGetWindowAttribute(w,DWMWA_EXTENDED_FRAME_BOUNDS,&r,sizeof r)))GetWindowRect(w,&r);return r;}
static int monitorHz(HWND w){MONITORINFOEXW info{};info.cbSize=sizeof info;if(GetMonitorInfoW(MonitorFromWindow(w,MONITOR_DEFAULTTONEAREST),reinterpret_cast<MONITORINFO*>(&info))){DEVMODEW mode{};mode.dmSize=sizeof mode;if(EnumDisplaySettingsW(info.szDevice,ENUM_CURRENT_SETTINGS,&mode)&&mode.dmDisplayFrequency>1)return int(mode.dmDisplayFrequency);}return 60;}
static bool foreground(HWND w){return GetAncestor(GetForegroundWindow(),GA_ROOT)==w && !IsIconic(w) && IsWindowVisible(w);}
static const char* shader=R"HLSL(
cbuffer Params:register(b0){uint W,H,TW,TH;float phase,mouseX,mouseY,mouseMix;};
Texture2D<float4> current:register(t0);
Texture2D<float4> previous:register(t1);
Texture2D<float4> vectors:register(t2);
RWTexture2D<float4> outputFlow:register(u0);
SamplerState linearClamp:register(s0);
float luma(float3 c){return dot(c,float3(.299,.587,.114));}
float lum(Texture2D<float4> t,int2 p){return luma(t.Load(int3(clamp(p,int2(0,0),int2(W-1,H-1)),0)).rgb);}
float cost(int2 p,int2 d){float v=0;[unroll]for(int y=-1;y<=1;y++)[unroll]for(int x=-1;x<=1;x++){int2 q=p+int2(x,y)*5;v+=abs(lum(current,q)-lum(previous,q-d));}return v/9;}
[numthreads(8,8,1)]void Motion(uint3 id:SV_DispatchThreadID){
 if(id.x>=TW||id.y>=TH)return; int2 p=min(int2(id.xy)*16+8,int2(W-1,H-1));
 float base=cost(p,int2(0,0)),best=base; int2 d=0;
 [unroll]for(int y=-2;y<=2;y++)[unroll]for(int x=-2;x<=2;x++){int2 q=int2(x,y)*8;float c=cost(p,q)+.0005*(abs(q.x)+abs(q.y));if(c<best){best=c;d=q;}}
 int2 coarse=d;[unroll]for(int j=-1;j<=1;j++)[unroll]for(int i=-1;i<=1;i++){int2 q=clamp(coarse+int2(i,j)*3,int2(-19,-19),int2(19,19));float c=cost(p,q)+.0005*(abs(q.x)+abs(q.y));if(c<best){best=c;d=q;}}
 int2 fine=d;[unroll]for(int j=-1;j<=1;j++)[unroll]for(int i=-1;i<=1;i++){int2 q=clamp(fine+int2(i,j),int2(-19,-19),int2(19,19));float c=cost(p,q)+.0005*(abs(q.x)+abs(q.y));if(c<best){best=c;d=q;}}
 float confidence=saturate((base-best)*18)*saturate(1-best*6);outputFlow[id.xy]=float4(float2(d),confidence,0);
}
struct Vert{float4 pos:SV_Position;};
Vert VS(uint id:SV_VertexID){Vert o;float2 p=float2((id<<1)&2,id&2);o.pos=float4(p*float2(2,-2)+float2(-1,1),0,1);return o;}
float4 PS(Vert i):SV_Target{
 float2 p=i.pos.xy;float2 size=float2(W,H);float2 uv=p/size;
 float4 v=vectors.SampleLevel(linearClamp,p/(16*float2(TW,TH)),0);
 float2 delta=lerp(v.xy*phase,float2(mouseX,mouseY),mouseMix)*v.z;
 float2 q=p-delta;
 float edge=min(min(q.x,q.y),min(W-q.x,H-q.y));
 float blend=saturate(edge/8);float3 a=current.SampleLevel(linearClamp,uv,0).rgb;
 float3 b=current.SampleLevel(linearClamp,q/size,0).rgb;
 return float4(lerp(a,b,blend),1);
}
)HLSL";
static com_ptr<ID3DBlob> compile(const char* entry,const char* profile){com_ptr<ID3DBlob> b,e;HRESULT hr=D3DCompile(shader,strlen(shader),"FG shaders",nullptr,nullptr,entry,profile,D3DCOMPILE_OPTIMIZATION_LEVEL3,0,b.put(),e.put());if(FAILED(hr)){std::string s=e?static_cast<const char*>(e->GetBufferPointer()):"Shader compilation failed";throw std::runtime_error(s);}return b;}
struct Params{UINT w,h,tw,th;float phase,x,y,mix;};
struct Image{com_ptr<ID3D11Texture2D> tex;com_ptr<ID3D11ShaderResourceView> srv;};
struct Engine{
 HWND overlay{};UINT w{},h{},tw{},th{};
 com_ptr<ID3D11Device> dev;com_ptr<ID3D11DeviceContext> ctx;com_ptr<IDXGIFactory2> factory;
 com_ptr<IDXGISwapChain2> swap;HANDLE waitable{};
 com_ptr<ID3D11RenderTargetView> rtv;com_ptr<ID3D11ComputeShader> cs;com_ptr<ID3D11VertexShader> vs;com_ptr<ID3D11PixelShader> ps;
 com_ptr<ID3D11Buffer> cb;com_ptr<ID3D11SamplerState> sampler;Image now,old,flow;com_ptr<ID3D11UnorderedAccessView> flowUav;
 IDirect3DDevice rtDevice{nullptr};bool have=false,history=false;
 ~Engine(){if(ctx){ctx->ClearState();ctx->Flush();}if(waitable)CloseHandle(waitable);}
 void init(HWND wnd){overlay=wnd;com_ptr<IDXGIFactory6> f6;ck(CreateDXGIFactory1(__uuidof(IDXGIFactory6),f6.put_void()));com_ptr<IDXGIAdapter1> chosen;
  for(UINT i=0;;i++){com_ptr<IDXGIAdapter1> a;HRESULT er=f6->EnumAdapterByGpuPreference(i,DXGI_GPU_PREFERENCE_HIGH_PERFORMANCE,__uuidof(IDXGIAdapter1),a.put_void());if(er==DXGI_ERROR_NOT_FOUND)break;ck(er);DXGI_ADAPTER_DESC1 desc{};ck(a->GetDesc1(&desc));if(desc.Flags&DXGI_ADAPTER_FLAG_SOFTWARE)continue;if(!chosen)chosen=a;if(desc.VendorId==0x10de){chosen=a;break;}}
  if(!chosen)throw std::runtime_error("No hardware GPU found");
  D3D_FEATURE_LEVEL level;ck(D3D11CreateDevice(chosen.get(),D3D_DRIVER_TYPE_UNKNOWN,nullptr,D3D11_CREATE_DEVICE_BGRA_SUPPORT,nullptr,0,D3D11_SDK_VERSION,dev.put(),&level,ctx.put()));if(level<D3D_FEATURE_LEVEL_11_0)throw std::runtime_error("Feature level 11_0 required");
  auto mt=ctx.try_as<ID3D11Multithread>();if(mt)mt->SetMultithreadProtected(TRUE);
  auto dx=dev.as<IDXGIDevice>();com_ptr<IDXGIAdapter> a;ck(dx->GetAdapter(a.put()));ck(a->GetParent(__uuidof(IDXGIFactory2),factory.put_void()));
  com_ptr<::IInspectable> ins;ck(CreateDirect3D11DeviceFromDXGIDevice(dx.get(),ins.put()));rtDevice=ins.as<IDirect3DDevice>();
  auto c=compile("Motion","cs_5_0");ck(dev->CreateComputeShader(c->GetBufferPointer(),c->GetBufferSize(),nullptr,cs.put()));c=compile("VS","vs_5_0");ck(dev->CreateVertexShader(c->GetBufferPointer(),c->GetBufferSize(),nullptr,vs.put()));c=compile("PS","ps_5_0");ck(dev->CreatePixelShader(c->GetBufferPointer(),c->GetBufferSize(),nullptr,ps.put()));
  D3D11_BUFFER_DESC bd{};bd.ByteWidth=sizeof(Params);bd.Usage=D3D11_USAGE_DEFAULT;bd.BindFlags=D3D11_BIND_CONSTANT_BUFFER;ck(dev->CreateBuffer(&bd,nullptr,cb.put()));
  D3D11_SAMPLER_DESC sd{};sd.Filter=D3D11_FILTER_MIN_MAG_LINEAR_MIP_POINT;sd.AddressU=sd.AddressV=sd.AddressW=D3D11_TEXTURE_ADDRESS_CLAMP;sd.ComparisonFunc=D3D11_COMPARISON_NEVER;sd.MaxAnisotropy=1;sd.MaxLOD=D3D11_FLOAT32_MAX;ck(dev->CreateSamplerState(&sd,sampler.put()));
 }
 Image image(UINT width,UINT height,DXGI_FORMAT fmt,UINT extra=0){Image i;D3D11_TEXTURE2D_DESC d{};d.Width=width;d.Height=height;d.MipLevels=d.ArraySize=1;d.Format=fmt;d.SampleDesc.Count=1;d.Usage=D3D11_USAGE_DEFAULT;d.BindFlags=D3D11_BIND_SHADER_RESOURCE|extra;ck(dev->CreateTexture2D(&d,nullptr,i.tex.put()));ck(dev->CreateShaderResourceView(i.tex.get(),nullptr,i.srv.put()));return i;}
 void resize(UINT width,UINT height){ctx->ClearState();rtv=nullptr;w=width;h=height;tw=(w+15)/16;th=(h+15)/16;have=history=false;
  if(!swap){DXGI_SWAP_CHAIN_DESC1 d{};d.Width=w;d.Height=h;d.Format=DXGI_FORMAT_B8G8R8A8_UNORM;d.SampleDesc.Count=1;d.BufferUsage=DXGI_USAGE_RENDER_TARGET_OUTPUT;d.BufferCount=2;d.SwapEffect=DXGI_SWAP_EFFECT_FLIP_DISCARD;d.Scaling=DXGI_SCALING_STRETCH;d.AlphaMode=DXGI_ALPHA_MODE_IGNORE;d.Flags=DXGI_SWAP_CHAIN_FLAG_FRAME_LATENCY_WAITABLE_OBJECT;com_ptr<IDXGISwapChain1> s;ck(factory->CreateSwapChainForHwnd(dev.get(),overlay,&d,nullptr,nullptr,s.put()));swap=s.as<IDXGISwapChain2>();factory->MakeWindowAssociation(overlay,DXGI_MWA_NO_ALT_ENTER);ck(swap->SetMaximumFrameLatency(1));waitable=swap->GetFrameLatencyWaitableObject();if(!waitable)throw std::runtime_error("Frame latency waitable object unavailable");}
  else ck(swap->ResizeBuffers(2,w,h,DXGI_FORMAT_B8G8R8A8_UNORM,DXGI_SWAP_CHAIN_FLAG_FRAME_LATENCY_WAITABLE_OBJECT));
  com_ptr<ID3D11Texture2D> buf;ck(swap->GetBuffer(0,__uuidof(ID3D11Texture2D),buf.put_void()));ck(dev->CreateRenderTargetView(buf.get(),nullptr,rtv.put()));
  now=image(w,h,DXGI_FORMAT_B8G8R8A8_UNORM);old=image(w,h,DXGI_FORMAT_B8G8R8A8_UNORM);flowUav=nullptr;flow=image(tw,th,DXGI_FORMAT_R16G16B16A16_FLOAT,D3D11_BIND_UNORDERED_ACCESS);ck(dev->CreateUnorderedAccessView(flow.tex.get(),nullptr,flowUav.put()));float zero[4]{};ctx->ClearUnorderedAccessViewFloat(flowUav.get(),zero);
 }
 void constants(float phase=0,float x=0,float y=0,float mix=0){Params p{w,h,tw,th,phase,x,y,mix};ctx->UpdateSubresource(cb.get(),0,nullptr,&p,0,0);}
 void capture(ID3D11Texture2D* t){D3D11_TEXTURE2D_DESC d{};t->GetDesc(&d);if(d.Width<w||d.Height<h)return;if(have)std::swap(now,old);D3D11_BOX box{0,0,0,w,h,1};ctx->CopySubresourceRegion(now.tex.get(),0,0,0,0,t,0,&box);history=have;have=true;if(!history)return;
  constants();ID3D11Buffer* b=cb.get();ID3D11ShaderResourceView* sr[]={now.srv.get(),old.srv.get()};ID3D11UnorderedAccessView* u=flowUav.get();ctx->CSSetShader(cs.get(),nullptr,0);ctx->CSSetConstantBuffers(0,1,&b);ctx->CSSetShaderResources(0,2,sr);ctx->CSSetUnorderedAccessViews(0,1,&u,nullptr);ctx->Dispatch((tw+7)/8,(th+7)/8,1);ID3D11ShaderResourceView* ns[2]{};ID3D11UnorderedAccessView* nu=nullptr;ctx->CSSetShaderResources(0,2,ns);ctx->CSSetUnorderedAccessViews(0,1,&nu,nullptr);ctx->CSSetShader(nullptr,nullptr,0);
 }
 HRESULT draw(float phase,float x,float y,float mix){constants(history?phase:0,x,y,history?mix:0);D3D11_VIEWPORT vp{0,0,float(w),float(h),0,1};ctx->RSSetViewports(1,&vp);ID3D11RenderTargetView* r=rtv.get();ctx->OMSetRenderTargets(1,&r,nullptr);ctx->IASetPrimitiveTopology(D3D11_PRIMITIVE_TOPOLOGY_TRIANGLELIST);ctx->VSSetShader(vs.get(),nullptr,0);ctx->PSSetShader(ps.get(),nullptr,0);ID3D11Buffer* b=cb.get();ctx->PSSetConstantBuffers(0,1,&b);ID3D11SamplerState* s=sampler.get();ctx->PSSetSamplers(0,1,&s);ID3D11ShaderResourceView* sr[]={now.srv.get(),nullptr,flow.srv.get()};ctx->PSSetShaderResources(0,3,sr);ctx->Draw(3,0);ID3D11ShaderResourceView* ns[3]{};ctx->PSSetShaderResources(0,3,ns);ctx->OMSetRenderTargets(0,nullptr,nullptr);return swap->Present(1,0);}
};
static LRESULT CALLBACK OverlayProc(HWND w,UINT msg,WPARAM wp,LPARAM lp){if(msg==WM_NCHITTEST)return HTTRANSPARENT;if(msg==WM_MOUSEACTIVATE)return MA_NOACTIVATE;return DefWindowProcW(w,msg,wp,lp);}
static void run(HWND target,int hz,bool camera,float gain){HWND overlay=nullptr;bool initialized=false;try{
 init_apartment(apartment_type::multi_threaded);initialized=true;if(!GraphicsCaptureSession::IsSupported())throw std::runtime_error("Windows Graphics Capture unavailable");
 RECT r=bounds(target);overlay=CreateWindowExW(WS_EX_TOPMOST|WS_EX_TOOLWINDOW|WS_EX_NOACTIVATE|WS_EX_TRANSPARENT,L"FGOutput",L"FG Output",WS_POPUP|WS_DISABLED,r.left,r.top,r.right-r.left,r.bottom-r.top,nullptr,nullptr,GetModuleHandleW(nullptr),nullptr);if(!overlay)throw std::runtime_error("Cannot create output window");SetWindowDisplayAffinity(overlay,WDA_EXCLUDEFROMCAPTURE);
 {
 Engine e;e.init(overlay);auto interop=get_activation_factory<GraphicsCaptureItem,::IGraphicsCaptureItemInterop>();GraphicsCaptureItem item{nullptr};ck(interop->CreateForWindow(target,guid_of<GraphicsCaptureItem>(),put_abi(item)));auto size=item.Size();if(size.Width<=0||size.Height<=0)throw std::runtime_error("Target window has no capture size");
 e.resize(size.Width,size.Height);auto pool=Direct3D11CaptureFramePool::CreateFreeThreaded(e.rtDevice,DirectXPixelFormat::B8G8R8A8UIntNormalized,2,size);auto session=pool.CreateCaptureSession(item);session.IsCursorCaptureEnabled(false);session.StartCapture();
 status(L"Waiting for game focus / first captured frame. F10 stops.");
 auto last=Clock::now(),report=last,next=last;double period=16.667;long long baseX=mx.load(),baseY=my.load();unsigned captures=0,presents=0;bool shown=false;RECT oldRect{};int displayHz=monitorHz(target);bool needPace=hz<displayHz;
 while(!stopping.load()&&IsWindow(target)){
  MSG msg;while(PeekMessageW(&msg,nullptr,0,0,PM_REMOVE)){TranslateMessage(&msg);DispatchMessageW(&msg);}
  if(!foreground(target)){if(shown){ShowWindow(overlay,SW_HIDE);shown=false;report=Clock::now();captures=presents=0;}std::this_thread::sleep_for(8ms);next=Clock::now();continue;}
  if(needPace&&Clock::now()<next){std::this_thread::sleep_for(100us);continue;}
  Direct3D11CaptureFrame frame{nullptr};for(int i=0;i<8;i++){auto f=pool.TryGetNextFrame();if(!f)break;frame=std::move(f);}
  if(frame){auto sz=frame.ContentSize();if(sz.Width>0&&sz.Height>0){if(sz.Width!=size.Width||sz.Height!=size.Height){frame.Close();frame=nullptr;size=sz;e.resize(size.Width,size.Height);pool.Recreate(e.rtDevice,DirectXPixelFormat::B8G8R8A8UIntNormalized,2,size);continue;}
   auto access=frame.Surface().as<::Windows::Graphics::DirectX::Direct3D11::IDirect3DDxgiInterfaceAccess>();com_ptr<ID3D11Texture2D> t;ck(access->GetInterface(__uuidof(ID3D11Texture2D),t.put_void()));auto arrival=Clock::now();if(e.have){double dt=ms(arrival-last);if(dt>=1&&dt<150)period=.8*period+.2*dt;}e.capture(t.get());last=arrival;baseX=mx.load();baseY=my.load();captures++;}frame.Close();}
  if(!e.have){std::this_thread::sleep_for(1ms);continue;}
  r=bounds(target);if(!shown||!EqualRect(&r,&oldRect)){SetWindowPos(overlay,HWND_TOPMOST,r.left,r.top,r.right-r.left,r.bottom-r.top,SWP_NOACTIVATE|SWP_SHOWWINDOW);shown=true;oldRect=r;displayHz=monitorHz(target);needPace=hz<displayHz;}
  if(WaitForSingleObject(e.waitable,8)!=WAIT_OBJECT_0)continue;
  auto now=Clock::now();float phase=float(std::clamp(ms(now-last)/std::max(period,1.0),0.0,1.0));float x=camera?std::clamp(float(mx.load()-baseX)*-gain,-32.f,32.f):0;float y=camera?std::clamp(float(my.load()-baseY)*-gain,-32.f,32.f):0;HRESULT hr=e.draw(phase,x,y,camera?.65f:0.f);if(hr==DXGI_STATUS_OCCLUDED){std::this_thread::sleep_for(16ms);}else{ck(hr);presents++;}
  auto interval=std::chrono::duration_cast<Clock::duration>(std::chrono::duration<double>(1.0/hz));next+=interval;if(next<now)next=now+interval;
  auto elapsed=ms(now-report);if(elapsed>=1000){std::wostringstream ss;ss<<std::fixed<<std::setprecision(1)<<L"Capture "<<captures*1000/elapsed<<L" / submitted "<<presents*1000/elapsed<<L" FPS | "<<e.w<<L"x"<<e.h;status(ss.str());captures=presents=0;report=now;}
 }
 session.Close();pool.Close();
 }
 status(L"Stopped. Select a window and press Start.");
 }catch(const winrt::hresult_error& er){std::wostringstream s;s<<L"Stopped: 0x"<<std::hex<<static_cast<unsigned long>(er.code().value)<<L" "<<er.message().c_str();status(s.str());}catch(const std::exception& er){std::string s=er.what();status(L"Stopped: "+std::wstring(s.begin(),s.end()));}catch(...){status(L"Stopped: unknown failure");}
 if(overlay)DestroyWindow(overlay);if(initialized)uninit_apartment();active=false;PostMessageW(panel,WM_DONE,0,0);
}
static BOOL CALLBACK EnumProc(HWND w,LPARAM){if(w==panel||!IsWindowVisible(w)||GetWindow(w,GW_OWNER)||GetWindowTextLengthW(w)==0)return TRUE;DWORD pid=0;GetWindowThreadProcessId(w,&pid);if(pid==GetCurrentProcessId())return TRUE;wchar_t title[512]{};GetWindowTextW(w,title,512);if(!*title)return TRUE;targets.push_back(w);SendMessageW(combo,CB_ADDSTRING,0,reinterpret_cast<LPARAM>(title));return TRUE;}
static void refresh(){targets.clear();SendMessageW(combo,CB_RESETCONTENT,0,0);EnumWindows(EnumProc,0);if(!targets.empty())SendMessageW(combo,CB_SETCURSEL,0,0);}
static void stop(){stopping=true;SetWindowTextW(startButton,L"Stopping...");}
static void toggle(){if(active){stop();return;}if(worker.joinable())worker.join();int i=int(SendMessageW(combo,CB_GETCURSEL,0,0));if(i<0||i>=int(targets.size())||!IsWindow(targets[i])){SetWindowTextW(statusBox,L"Refresh and select a valid game window.");return;}wchar_t v[64]{};GetWindowTextW(hzBox,v,64);int hz=std::clamp(_wtoi(v),30,500);GetWindowTextW(gainBox,v,64);float gain=float(std::clamp(wcstod(v,nullptr),0.0,10.0));bool camera=SendMessageW(cameraBox,BM_GETCHECK,0,0)==BST_CHECKED;stopping=false;active=true;HWND target=targets[i];SetWindowTextW(startButton,L"Stop (F10)");SetForegroundWindow(target);worker=std::thread(run,target,hz,camera,gain);}
static HWND control(HWND w,const wchar_t* cls,const wchar_t* label,DWORD style,int x,int y,int width,int height,int id=0){HWND c=CreateWindowExW(0,cls,label,WS_CHILD|WS_VISIBLE|style,x,y,width,height,w,reinterpret_cast<HMENU>(INT_PTR(id)),GetModuleHandleW(nullptr),nullptr);SendMessageW(c,WM_SETFONT,reinterpret_cast<WPARAM>(GetStockObject(DEFAULT_GUI_FONT)),TRUE);return c;}
static LRESULT CALLBACK PanelProc(HWND w,UINT msg,WPARAM wp,LPARAM lp){switch(msg){
 case WM_CREATE: panel=w;control(w,L"STATIC",L"FG / Frameless GPU reprojection",0,20,15,460,23);control(w,L"STATIC",L"Game window (borderless / windowed)",0,20,48,420,20);combo=control(w,L"COMBOBOX",L"",CBS_DROPDOWNLIST|WS_VSCROLL,20,72,360,240,100);control(w,L"BUTTON",L"Refresh",BS_PUSHBUTTON,388,72,85,25,101);control(w,L"STATIC",L"Output limit (Hz)",0,20,112,150,20);hzBox=control(w,L"EDIT",L"320",WS_BORDER|ES_NUMBER,180,108,70,25);cameraBox=control(w,L"BUTTON",L"Experimental mouse camera correction",BS_AUTOCHECKBOX,20,147,360,25);control(w,L"STATIC",L"Pixels / mouse count",0,20,184,155,20);gainBox=control(w,L"EDIT",L"0.20",WS_BORDER,180,180,70,25);startButton=control(w,L"BUTTON",L"Start (F10)",BS_PUSHBUTTON,20,222,160,34,102);statusBox=control(w,L"STATIC",L"Select a game window. F10 toggles output.",0,20,272,460,58);control(w,L"STATIC",L"External capture only. No game injection. SDR only.",0,20,332,460,23);refresh();{RAWINPUTDEVICE rid{1,2,RIDEV_INPUTSINK,w};if(!RegisterRawInputDevices(&rid,1,sizeof rid))SetWindowTextW(statusBox,L"Raw input unavailable; image motion still works.");}if(!RegisterHotKey(w,1,MOD_NOREPEAT,VK_F10))SetWindowTextW(statusBox,L"F10 unavailable; use Start / Stop buttons.");return 0;
 case WM_COMMAND:if(LOWORD(wp)==101)refresh();else if(LOWORD(wp)==102)toggle();return 0;
 case WM_HOTKEY:if(wp==1)toggle();return 0;
 case WM_INPUT:{UINT n=0;if(GetRawInputData(reinterpret_cast<HRAWINPUT>(lp),RID_INPUT,nullptr,&n,sizeof(RAWINPUTHEADER))==0&&n){std::vector<RAWINPUT> b((n+sizeof(RAWINPUT)-1)/sizeof(RAWINPUT));if(GetRawInputData(reinterpret_cast<HRAWINPUT>(lp),RID_INPUT,b.data(),&n,sizeof(RAWINPUTHEADER))==n){auto p=b.data();if(p->header.dwType==RIM_TYPEMOUSE&&!(p->data.mouse.usFlags&MOUSE_MOVE_ABSOLUTE)){mx.fetch_add(p->data.mouse.lLastX);my.fetch_add(p->data.mouse.lLastY);}}}return DefWindowProcW(w,msg,wp,lp);}
 case WM_STATUS:{std::unique_ptr<std::wstring> s(reinterpret_cast<std::wstring*>(lp));SetWindowTextW(statusBox,s->c_str());return 0;}
 case WM_DONE:if(!active)SetWindowTextW(startButton,L"Start (F10)");return 0;
 case WM_CLOSE:stopping=true;if(worker.joinable())worker.join();DestroyWindow(w);return 0;
 case WM_DESTROY:UnregisterHotKey(w,1);PostQuitMessage(0);return 0;
 }return DefWindowProcW(w,msg,wp,lp);}
int WINAPI wWinMain(HINSTANCE inst,HINSTANCE,PWSTR,int show){SetProcessDpiAwarenessContext(DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2);WNDCLASSW p{};p.hInstance=inst;p.lpfnWndProc=PanelProc;p.lpszClassName=L"FGPanel";p.hCursor=LoadCursorW(nullptr,IDC_ARROW);p.hbrBackground=reinterpret_cast<HBRUSH>(COLOR_WINDOW+1);RegisterClassW(&p);WNDCLASSW o{};o.hInstance=inst;o.lpfnWndProc=OverlayProc;o.lpszClassName=L"FGOutput";o.hCursor=LoadCursorW(nullptr,IDC_ARROW);RegisterClassW(&o);HWND w=CreateWindowW(L"FGPanel",L"FG Frameless | Blackwell",WS_OVERLAPPED|WS_CAPTION|WS_SYSMENU|WS_MINIMIZEBOX,CW_USEDEFAULT,CW_USEDEFAULT,510,410,nullptr,nullptr,inst,nullptr);if(!w)return 1;ShowWindow(w,show);MSG m;while(GetMessageW(&m,nullptr,0,0)>0){TranslateMessage(&m);DispatchMessageW(&m);}return 0;}
