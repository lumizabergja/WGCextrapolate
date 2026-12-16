#define WIN32_LEAN_AND_MEAN
#define NOMINMAX
#include <windows.h>
#include <d3d11.h>
#include <dxgi1_5.h>
#include <d3dcompiler.h>
#include <dwmapi.h>
#include <mmsystem.h>
#include <windows.graphics.capture.interop.h>
#include <windows.graphics.directx.direct3d11.interop.h>
#include <winrt/Windows.Foundation.h>
#include <winrt/Windows.Graphics.Capture.h>
#include <winrt/Windows.Graphics.DirectX.h>
#include <winrt/Windows.Graphics.DirectX.Direct3D11.h>
#include <algorithm>
#include <chrono>
#include <vector>
#include <string>
#include <cmath>
#include <cstdio>
#include <cstring>
#include <cwchar>
using namespace winrt;
using namespace winrt::Windows::Graphics::Capture;
using namespace winrt::Windows::Graphics::DirectX;
using namespace winrt::Windows::Graphics::DirectX::Direct3D11;
using Clock=std::chrono::steady_clock;
double now(){return std::chrono::duration<double>(Clock::now().time_since_epoch()).count();}
const char* shader=R"HLSL(
Texture2D<float4> cur:register(t0);
Texture2D<float4> prev:register(t1);
Texture2D<float2> gflow:register(t2);
Texture2D<float2> lflow:register(t3);
RWTexture2D<float2> gout:register(u0);
RWTexture2D<float2> lout:register(u1);
SamplerState smp:register(s0);
cbuffer C:register(b0){float2 dims;float horizon;float hasPrev;float2 mouse;float warp;float unused;}
float lum(float3 p){return dot(p,float3(.299,.587,.114));}
float diff(int2 p,int2 v){
 int2 q=clamp(p-v,int2(0,0),int2(dims)-1);
 return abs(lum(cur.Load(int3(p,0)).rgb)-lum(prev.Load(int3(q,0)).rgb));
}
float gcost(int2 v){
 float s=0;
 [loop]for(int y=1;y<=5;y++)[loop]for(int x=1;x<=7;x++){
 int2 p=int2(dims*float2(x/8.0,y/7.0));
 s+=diff(p,v);
 }
 return s+0.001*length(float2(v));
}
[numthreads(1,1,1)]void globalCS(uint3 id:SV_DispatchThreadID){
 int2 best=0;float cost=gcost(best);
 [loop]for(int y=-16;y<=16;y+=4)[loop]for(int x=-16;x<=16;x+=4){
 int2 v=int2(x,y);float e=gcost(v);if(e<cost){cost=e;best=v;}}
 int2 coarse=best;
 [loop]for(int y=-2;y<=2;y++)[loop]for(int x=-2;x<=2;x++){
 int2 v=coarse+int2(x,y);float e=gcost(v);if(e<cost){cost=e;best=v;}}
 gout[uint2(0,0)]=float2(best);
}
float localCost(int2 p,int2 v){
 float e=0;
 [unroll]for(int y=-4;y<=4;y+=4)[unroll]for(int x=-4;x<=4;x+=4)
 e+=diff(clamp(p+int2(x,y),int2(0,0),int2(dims)-1),v);
 return e+0.001*length(float2(v));
}
[numthreads(8,8,1)]void localCS(uint3 id:SV_DispatchThreadID){
 uint w,h;lout.GetDimensions(w,h);if(id.x>=w||id.y>=h)return;
 int2 p=min(int2(id.xy)*16+8,int2(dims)-1);
 int2 g=int2(gflow.Load(int3(0,0,0)));
 int2 best=0;float e=localCost(p,best);
 float a=localCost(p,g);if(a<e){e=a;best=g;}
 [unroll]for(int y=-4;y<=4;y+=4)[unroll]for(int x=-4;x<=4;x+=4){
 int2 v=g+int2(x,y);float z=localCost(p,v);if(z<e){e=z;best=v;}}
 lout[id.xy]=float2(best);
}
struct V{float4 pos:SV_Position;float2 uv:TEXCOORD0;};
V vs(uint id:SV_VertexID){V o;float2 p=float2((id<<1)&2,id&2);o.uv=p;o.pos=float4(p*float2(2,-2)+float2(-1,1),0,1);return o;}
float4 ps(V i):SV_Target{
 float4 c=cur.SampleLevel(smp,i.uv,0);if(hasPrev<.5)return c;
 float2 g=gflow.Load(int3(0,0,0));
 float2 f=lflow.SampleLevel(smp,i.uv,0);
 float2 displacement=f*horizon;
 if(warp>.5)displacement+=(mouse-g*horizon);
 // Keep clearly stationary regions and small central crosshair area stable.
 if(length(f)<.25 && length(g)>1)displacement=0;
 if(all(abs((i.uv-.5)*dims)<float2(5,5)))displacement=0;
 float2 uv=i.uv-displacement/dims;
 if(any(uv<0)||any(uv>1))return c;
 return cur.SampleLevel(smp,uv,0);
}
)HLSL";
struct CB{float w,h,horizon,hasPrev,mx,my,warp,pad;};
HWND ui{},overlay{},combo{},warpCheck{},scaleEdit{},statusLabel{},target{};
std::vector<HWND> windows;
bool running=false; long mouseX=0,mouseY=0;
com_ptr<ID3D11Device> dev;com_ptr<ID3D11DeviceContext> ctx;
com_ptr<IDXGISwapChain1> presentSwap;com_ptr<ID3D11RenderTargetView> rtv;
com_ptr<ID3D11Texture2D> images[2],gt,lt;
com_ptr<ID3D11ShaderResourceView> views[2],gs,ls;
com_ptr<ID3D11UnorderedAccessView> gu,lu;
com_ptr<ID3D11ComputeShader> gc,lc;com_ptr<ID3D11VertexShader> vs;
com_ptr<ID3D11PixelShader> ps;com_ptr<ID3D11Buffer> cb;
com_ptr<ID3D11SamplerState> sampler;
IDirect3DDevice rtdev{nullptr};GraphicsCaptureItem item{nullptr};
Direct3D11CaptureFramePool pool{nullptr};GraphicsCaptureSession session{nullptr};
int W=0,H=0,current=0,frames=0;bool tearing=false;HANDLE latency=nullptr;
double last=0,interval=1./60.,next=0,refresh=320.,statTime=0;int capCount=0,outCount=0;
void status(const wchar_t* s){SetWindowTextW(statusLabel,s);}
void clearBindings(){
 ID3D11ShaderResourceView* z[4]={};ID3D11UnorderedAccessView* u[2]={};
 ctx->CSSetShaderResources(0,4,z);ctx->CSSetUnorderedAccessViews(0,2,u,nullptr);
 ctx->PSSetShaderResources(0,4,z);
}
com_ptr<ID3DBlob> compile(const char* entry,const char* profile){
 com_ptr<ID3DBlob>b,e;HRESULT hr=D3DCompile(shader,strlen(shader),nullptr,nullptr,nullptr,entry,profile,D3DCOMPILE_OPTIMIZATION_LEVEL3,0,b.put(),e.put());
 if(FAILED(hr)){if(e)OutputDebugStringA((char*)e->GetBufferPointer());check_hresult(hr);}return b;
}
void constants(CB x){ctx->UpdateSubresource(cb.get(),0,nullptr,&x,0,0);}
void flowTexture(int w,int h,com_ptr<ID3D11Texture2D>&t,com_ptr<ID3D11ShaderResourceView>&s,com_ptr<ID3D11UnorderedAccessView>&u){
 D3D11_TEXTURE2D_DESC d{};d.Width=w;d.Height=h;d.MipLevels=d.ArraySize=1;d.Format=DXGI_FORMAT_R32G32_FLOAT;d.SampleDesc.Count=1;d.BindFlags=D3D11_BIND_SHADER_RESOURCE|D3D11_BIND_UNORDERED_ACCESS;
 check_hresult(dev->CreateTexture2D(&d,nullptr,t.put()));check_hresult(dev->CreateShaderResourceView(t.get(),nullptr,s.put()));check_hresult(dev->CreateUnorderedAccessView(t.get(),nullptr,u.put()));
}
void stop(){
 running=false;ShowWindow(overlay,SW_HIDE);
 if(session){session.Close();session=nullptr;}if(pool){pool.Close();pool=nullptr;}item=nullptr;
 if(ctx){ctx->ClearState();ctx->Flush();}
 if(latency){CloseHandle(latency);latency=nullptr;}
 rtv=nullptr;presentSwap=nullptr;for(int i=0;i<2;i++){views[i]=nullptr;images[i]=nullptr;}
 gu=nullptr;lu=nullptr;gs=nullptr;ls=nullptr;gt=nullptr;lt=nullptr;
 gc=nullptr;lc=nullptr;vs=nullptr;ps=nullptr;cb=nullptr;sampler=nullptr;
 rtdev=nullptr;ctx=nullptr;dev=nullptr;target=nullptr;status(L"Stopped");
}
void place(){
 RECT r{};if(FAILED(DwmGetWindowAttribute(target,DWMWA_EXTENDED_FRAME_BOUNDS,&r,sizeof(r))))GetWindowRect(target,&r);
 SetWindowPos(overlay,HWND_TOPMOST,r.left,r.top,r.right-r.left,r.bottom-r.top,SWP_NOACTIVATE|SWP_SHOWWINDOW);
}
void start(){
 stop();int idx=(int)SendMessageW(combo,CB_GETCURSEL,0,0);if(idx<0||idx>=(int)windows.size())return;
 target=windows[idx];if(!IsWindow(target))return;
 if(!GraphicsCaptureSession::IsSupported())throw hresult_error(E_NOTIMPL);
 D3D_FEATURE_LEVEL level;
 check_hresult(D3D11CreateDevice(nullptr,D3D_DRIVER_TYPE_HARDWARE,nullptr,D3D11_CREATE_DEVICE_BGRA_SUPPORT,nullptr,0,D3D11_SDK_VERSION,dev.put(),&level,ctx.put()));
 auto dx=dev.as<IDXGIDevice>();com_ptr<::IInspectable> inspect;
 check_hresult(CreateDirect3D11DeviceFromDXGIDevice(dx.get(),inspect.put()));rtdev=inspect.as<IDirect3DDevice>();
 auto interop=get_activation_factory<GraphicsCaptureItem,IGraphicsCaptureItemInterop>();
 check_hresult(interop->CreateForWindow(target,guid_of<GraphicsCaptureItem>(),put_abi(item)));
 auto sz=item.Size();W=sz.Width;H=sz.Height;if(W<32||H<32)throw hresult_error(E_INVALIDARG);
 pool=Direct3D11CaptureFramePool::CreateFreeThreaded(rtdev,DirectXPixelFormat::B8G8R8A8UIntNormalized,2,sz);
 session=pool.CreateCaptureSession(item);try{session.IsCursorCaptureEnabled(false);}catch(...){}
 com_ptr<IDXGIAdapter> adapter;check_hresult(dx->GetAdapter(adapter.put()));
 com_ptr<IDXGIFactory2> factory;check_hresult(adapter->GetParent(__uuidof(IDXGIFactory2),factory.put_void()));
 tearing=false;auto f5=factory.try_as<IDXGIFactory5>();BOOL allow=FALSE;
 if(f5&&SUCCEEDED(f5->CheckFeatureSupport(DXGI_FEATURE_PRESENT_ALLOW_TEARING,&allow,sizeof(allow))))tearing=allow!=FALSE;
 DXGI_SWAP_CHAIN_DESC1 sd{};sd.Width=W;sd.Height=H;sd.Format=DXGI_FORMAT_B8G8R8A8_UNORM;sd.SampleDesc.Count=1;sd.BufferUsage=DXGI_USAGE_RENDER_TARGET_OUTPUT;sd.BufferCount=2;sd.SwapEffect=DXGI_SWAP_EFFECT_FLIP_DISCARD;sd.Scaling=DXGI_SCALING_STRETCH;sd.Flags=DXGI_SWAP_CHAIN_FLAG_FRAME_LATENCY_WAITABLE_OBJECT|(tearing?DXGI_SWAP_CHAIN_FLAG_ALLOW_TEARING:0);
 check_hresult(factory->CreateSwapChainForHwnd(dev.get(),overlay,&sd,nullptr,nullptr,presentSwap.put()));
 auto sc2=presentSwap.as<IDXGISwapChain2>();check_hresult(sc2->SetMaximumFrameLatency(1));latency=sc2->GetFrameLatencyWaitableObject();
 com_ptr<ID3D11Texture2D> back;check_hresult(presentSwap->GetBuffer(0,__uuidof(ID3D11Texture2D),back.put_void()));check_hresult(dev->CreateRenderTargetView(back.get(),nullptr,rtv.put()));
 D3D11_TEXTURE2D_DESC td{};td.Width=W;td.Height=H;td.MipLevels=td.ArraySize=1;td.Format=DXGI_FORMAT_B8G8R8A8_UNORM;td.SampleDesc.Count=1;td.BindFlags=D3D11_BIND_SHADER_RESOURCE;
 for(int i=0;i<2;i++){check_hresult(dev->CreateTexture2D(&td,nullptr,images[i].put()));check_hresult(dev->CreateShaderResourceView(images[i].get(),nullptr,views[i].put()));}
 flowTexture(1,1,gt,gs,gu);flowTexture((W+15)/16,(H+15)/16,lt,ls,lu);
 auto b=compile("globalCS","cs_5_0");check_hresult(dev->CreateComputeShader(b->GetBufferPointer(),b->GetBufferSize(),nullptr,gc.put()));
 b=compile("localCS","cs_5_0");check_hresult(dev->CreateComputeShader(b->GetBufferPointer(),b->GetBufferSize(),nullptr,lc.put()));
 b=compile("vs","vs_5_0");check_hresult(dev->CreateVertexShader(b->GetBufferPointer(),b->GetBufferSize(),nullptr,vs.put()));
 b=compile("ps","ps_5_0");check_hresult(dev->CreatePixelShader(b->GetBufferPointer(),b->GetBufferSize(),nullptr,ps.put()));
 D3D11_BUFFER_DESC bd{};bd.ByteWidth=sizeof(CB);bd.BindFlags=D3D11_BIND_CONSTANT_BUFFER;check_hresult(dev->CreateBuffer(&bd,nullptr,cb.put()));
 D3D11_SAMPLER_DESC sp{};sp.Filter=D3D11_FILTER_MIN_MAG_LINEAR_MIP_POINT;sp.AddressU=sp.AddressV=sp.AddressW=D3D11_TEXTURE_ADDRESS_CLAMP;sp.MaxLOD=D3D11_FLOAT32_MAX;sp.ComparisonFunc=D3D11_COMPARISON_NEVER;check_hresult(dev->CreateSamplerState(&sp,sampler.put()));
 MONITORINFOEXW mi{};mi.cbSize=sizeof(mi);DEVMODEW dm{};dm.dmSize=sizeof(dm);refresh=320;
 if(GetMonitorInfoW(MonitorFromWindow(target,MONITOR_DEFAULTTONEAREST),reinterpret_cast<MONITORINFO*>(&mi))&&EnumDisplaySettingsW(mi.szDevice,ENUM_CURRENT_SETTINGS,&dm)&&dm.dmDisplayFrequency>1)refresh=dm.dmDisplayFrequency;
 frames=capCount=outCount=0;current=0;last=0;interval=1./60.;next=statTime=now();mouseX=mouseY=0;
 session.StartCapture();running=true;SetForegroundWindow(target);status(L"Running (experimental WGC / DX11)");
}
void tick(){
 if(!IsWindow(target)){stop();return;}
 auto f=pool.TryGetNextFrame();
 if(f){
 auto latest=f;while(auto n=pool.TryGetNextFrame()){latest.Close();latest=n;}
 auto sz=latest.ContentSize();if(sz.Width!=W||sz.Height!=H){latest.Close();stop();status(L"Window resized: press Start again.");return;}
 auto access=latest.Surface().as<::Windows::Graphics::DirectX::Direct3D11::IDirect3DDxgiInterfaceAccess>();
 com_ptr<ID3D11Texture2D> tex;check_hresult(access->GetInterface(__uuidof(ID3D11Texture2D),tex.put_void()));
 clearBindings();current=1-current;ctx->CopyResource(images[current].get(),tex.get());latest.Close();
 double t=now();if(last>0)interval=std::clamp(t-last,0.001,0.1);last=t;mouseX=mouseY=0;frames=std::min(frames+1,2);capCount++;
 if(frames>=2){
 constants({float(W),float(H),0,1,0,0,0,0});ID3D11Buffer* c=cb.get();ctx->CSSetConstantBuffers(0,1,&c);
 ID3D11ShaderResourceView* s[]={views[current].get(),views[1-current].get(),nullptr};ctx->CSSetShaderResources(0,3,s);
 ID3D11UnorderedAccessView* u=gu.get();ctx->CSSetUnorderedAccessViews(0,1,&u,nullptr);ctx->CSSetShader(gc.get(),nullptr,0);ctx->Dispatch(1,1,1);
 ID3D11UnorderedAccessView* nullU=nullptr;ctx->CSSetUnorderedAccessViews(0,1,&nullU,nullptr);
 s[2]=gs.get();ctx->CSSetShaderResources(0,3,s);u=lu.get();ctx->CSSetUnorderedAccessViews(1,1,&u,nullptr);ctx->CSSetShader(lc.get(),nullptr,0);ctx->Dispatch(((W+15)/16+7)/8,((H+15)/16+7)/8,1);clearBindings();
 }}
 double t=now();if(GetForegroundWindow()!=target||IsIconic(target)){ShowWindow(overlay,SW_HIDE);next=t;return;}
 if(!frames||t<next)return;
 if(latency&&WaitForSingleObject(latency,0)!=WAIT_OBJECT_0)return;
 next+=1./refresh;if(next<t)next=t+1./refresh;
 if(!IsWindowVisible(overlay))place();
 float horizon=float(std::clamp((t-last)/interval,0.,2.));
 wchar_t txt[32]{};GetWindowTextW(scaleEdit,txt,32);float gain=float(wcstod(txt,nullptr));gain=std::clamp(gain,-8.f,8.f);
 bool warp=SendMessageW(warpCheck,BM_GETCHECK,0,0)==BST_CHECKED;
 constants({float(W),float(H),horizon,float(frames>=2),std::clamp(-mouseX*gain,-128.f,128.f),std::clamp(mouseY*gain,-128.f,128.f),float(warp),0});
 ID3D11Buffer* c=cb.get();ctx->PSSetConstantBuffers(0,1,&c);
 ID3D11ShaderResourceView* s[]={views[current].get(),nullptr,gs.get(),ls.get()};ctx->PSSetShaderResources(0,4,s);ID3D11SamplerState* sam=sampler.get();ctx->PSSetSamplers(0,1,&sam);
 ID3D11RenderTargetView* rt=rtv.get();ctx->OMSetRenderTargets(1,&rt,nullptr);D3D11_VIEWPORT vp{0,0,float(W),float(H),0,1};ctx->RSSetViewports(1,&vp);
 ctx->IASetPrimitiveTopology(D3D11_PRIMITIVE_TOPOLOGY_TRIANGLELIST);ctx->VSSetShader(vs.get(),nullptr,0);ctx->PSSetShader(ps.get(),nullptr,0);ctx->Draw(3,0);clearBindings();
 HRESULT hr=presentSwap->Present(0,tearing?DXGI_PRESENT_ALLOW_TEARING:0);if(FAILED(hr))check_hresult(hr);outCount++;
 if(t-statTime>=1.){wchar_t str[128];swprintf_s(str,L"Capture %.0f / submitted %.0f FPS | target %.0f Hz",capCount/(t-statTime),outCount/(t-statTime),refresh);status(str);capCount=outCount=0;statTime=t;}
}
BOOL CALLBACK enumerate(HWND h,LPARAM){
 if(h==ui||h==overlay||!IsWindowVisible(h)||GetWindow(h,GW_OWNER))return TRUE;
 wchar_t title[256]{};GetWindowTextW(h,title,256);if(!title[0])return TRUE;
 windows.push_back(h);SendMessageW(combo,CB_ADDSTRING,0,(LPARAM)title);return TRUE;
}
void refreshList(){windows.clear();SendMessageW(combo,CB_RESETCONTENT,0,0);EnumWindows(enumerate,0);if(!windows.empty())SendMessageW(combo,CB_SETCURSEL,0,0);}
LRESULT CALLBACK overlayProc(HWND h,UINT m,WPARAM w,LPARAM l){if(m==WM_NCHITTEST)return HTTRANSPARENT;if(m==WM_MOUSEACTIVATE)return MA_NOACTIVATE;return DefWindowProcW(h,m,w,l);}
LRESULT CALLBACK proc(HWND h,UINT m,WPARAM w,LPARAM l){
 if(m==WM_COMMAND){try{switch(LOWORD(w)){case 1:refreshList();break;case 2:start();break;case 3:stop();break;}}catch(hresult_error const& e){stop();MessageBoxW(h,e.message().c_str(),L"FG initialization failed",MB_ICONERROR);}return 0;}
 if(m==WM_HOTKEY){stop();return 0;}
 if(m==WM_INPUT&&running&&GetForegroundWindow()==target){RAWINPUT r{};UINT n=sizeof(r);if(GetRawInputData((HRAWINPUT)l,RID_INPUT,&r,&n,sizeof(RAWINPUTHEADER))==sizeof(r)&&r.header.dwType==RIM_TYPEMOUSE&&!(r.data.mouse.usFlags&MOUSE_MOVE_ABSOLUTE)){mouseX=std::clamp(mouseX+r.data.mouse.lLastX,-10000L,10000L);mouseY=std::clamp(mouseY+r.data.mouse.lLastY,-10000L,10000L);}return DefWindowProcW(h,m,w,l);}
 if(m==WM_DESTROY){stop();PostQuitMessage(0);return 0;}return DefWindowProcW(h,m,w,l);
}
int WINAPI wWinMain(HINSTANCE inst,HINSTANCE,PWSTR,int){
 init_apartment(apartment_type::single_threaded);SetProcessDPIAware();timeBeginPeriod(1);
 WNDCLASSW wc{};wc.hInstance=inst;wc.lpfnWndProc=proc;wc.lpszClassName=L"FGFusionControl";wc.hCursor=LoadCursor(nullptr,IDC_ARROW);wc.hbrBackground=(HBRUSH)(COLOR_WINDOW+1);RegisterClassW(&wc);
 wc.lpfnWndProc=overlayProc;wc.lpszClassName=L"FGFusionPresent";wc.hbrBackground=nullptr;RegisterClassW(&wc);
 ui=CreateWindowW(L"FGFusionControl",L"FG Fusion V1 - experimental live prototype",WS_OVERLAPPED|WS_CAPTION|WS_SYSMENU|WS_MINIMIZEBOX,100,100,530,255,nullptr,nullptr,inst,nullptr);
 overlay=CreateWindowExW(WS_EX_TOPMOST|WS_EX_TRANSPARENT|WS_EX_NOACTIVATE|WS_EX_TOOLWINDOW,L"FGFusionPresent",L"",WS_POPUP,0,0,1,1,nullptr,nullptr,inst,nullptr);
 auto ctrl=[&](const wchar_t*cls,const wchar_t* label,DWORD style,int x,int y,int ww,int hh,int id){return CreateWindowW(cls,label,WS_CHILD|WS_VISIBLE|style,x,y,ww,hh,ui,(HMENU)(INT_PTR)id,inst,nullptr);};
 combo=ctrl(L"COMBOBOX",L"",CBS_DROPDOWNLIST|WS_VSCROLL,12,15,385,300,10);ctrl(L"BUTTON",L"Refresh",BS_PUSHBUTTON,410,15,90,28,1);
 ctrl(L"BUTTON",L"Start",BS_PUSHBUTTON,12,55,125,35,2);ctrl(L"BUTTON",L"Stop",BS_PUSHBUTTON,148,55,125,35,3);
 warpCheck=ctrl(L"BUTTON",L"Experimental mouse warp",BS_AUTOCHECKBOX,12,105,220,25,11);
 ctrl(L"STATIC",L"Pixels/count:",0,240,105,100,22,0);scaleEdit=ctrl(L"EDIT",L"0.5",WS_BORDER|ES_AUTOHSCROLL,350,105,65,24,12);
 statusLabel=ctrl(L"STATIC",L"Select a borderless game window.",0,12,143,490,24,0);
 ctrl(L"STATIC",L"Ctrl+Alt+F12 stops capture. WGC / DX11, not NVIDIA Reflex.",0,12,175,490,24,0);
 RAWINPUTDEVICE rid{1,2,RIDEV_INPUTSINK,ui};RegisterRawInputDevices(&rid,1,sizeof(rid));RegisterHotKey(ui,1,MOD_CONTROL|MOD_ALT|MOD_NOREPEAT,VK_F12);
 refreshList();ShowWindow(ui,SW_SHOW);
 MSG msg{};for(;;){while(PeekMessageW(&msg,nullptr,0,0,PM_REMOVE)){if(msg.message==WM_QUIT){timeEndPeriod(1);return 0;}TranslateMessage(&msg);DispatchMessageW(&msg);}
 if(running){try{tick();}catch(hresult_error const&e){stop();MessageBoxW(ui,e.message().c_str(),L"FG capture error",MB_ICONERROR);}Sleep(1);}else WaitMessage();}
}
