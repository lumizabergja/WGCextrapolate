#define WIN32_LEAN_AND_MEAN
#define NOMINMAX
#include <windows.h>
#include <d3d11.h>
#include <dxgi1_3.h>
#include <d3dcompiler.h>
#include <dcomp.h>
#include <dwmapi.h>
#include <windows.graphics.capture.interop.h>
#include <windows.graphics.directx.direct3d11.interop.h>
#include <winrt/Windows.Foundation.h>
#include <winrt/Windows.Graphics.Capture.h>
#include <winrt/Windows.Graphics.DirectX.h>
#include <winrt/Windows.Graphics.DirectX.Direct3D11.h>
#include <iostream>
#include <fstream>
#include <string>
#include <iomanip>
#include <cwctype>
#include <stdexcept>
#include "policy.h"
#include "shader.h"
using namespace winrt;
using namespace winrt::Windows::Graphics::Capture;
using namespace winrt::Windows::Graphics::DirectX;
using namespace winrt::Windows::Graphics::DirectX::Direct3D11;
using Access=::Windows::Graphics::DirectX::Direct3D11::IDirect3DDxgiInterfaceAccess;
static bool quit=false, enabled=true, hud=true, visible=true;
static LARGE_INTEGER freq;
static double now(){LARGE_INTEGER t;QueryPerformanceCounter(&t);return double(t.QuadPart)/freq.QuadPart;}
static LRESULT CALLBACK wndproc(HWND w,UINT m,WPARAM a,LPARAM b){
 if(m==WM_DESTROY){quit=true;PostQuitMessage(0);return 0;}
 if(m==WM_NCHITTEST) return HTTRANSPARENT;
 if(m==WM_MOUSEACTIVATE) return MA_NOACTIVATE;
 if(m==WM_HOTKEY){if(a==1)quit=true; if(a==2)enabled=!enabled; if(a==3)hud=!hud; if(a==4)visible=!visible;return 0;}
 return DefWindowProcW(w,m,a,b);
}
static bool pump(){MSG m;while(PeekMessageW(&m,nullptr,0,0,PM_REMOVE)){if(m.message==WM_QUIT)quit=true;TranslateMessage(&m);DispatchMessageW(&m);}return !quit;}
static std::wstring title(HWND w){wchar_t buf[512]{};GetWindowTextW(w,buf,512);std::wstring s(buf);for(auto& c:s)c=std::towlower(c);return s;}
static HWND findLeague(){HWND w=GetForegroundWindow();auto t=title(w);if(t.find(L"league of legends")!=std::wstring::npos && (t.find(L"(tm)")!=std::wstring::npos||t.find(L"game")!=std::wstring::npos))return w;return nullptr;}
static RECT bounds(HWND w){RECT r{};GetClientRect(w,&r);POINT p{0,0};ClientToScreen(w,&p);OffsetRect(&r,p.x,p.y);return r;}
static com_ptr<ID3DBlob> compile(const char* entry,const char* profile){com_ptr<ID3DBlob> out,err;HRESULT h=D3DCompile(shaders,sizeof(shaders)-1,"FG",nullptr,nullptr,entry,profile,D3DCOMPILE_OPTIMIZATION_LEVEL3,0,out.put(),err.put());if(FAILED(h)&&err)std::cerr<<static_cast<const char*>(err->GetBufferPointer())<<"\n";check_hresult(h);return out;}
struct alignas(16) Config {UINT w,h,grid,hud;float factor,strength,pad[2];};
struct Texture {com_ptr<ID3D11Texture2D> tex;com_ptr<ID3D11ShaderResourceView> srv;};
int wmain(int argc,wchar_t** argv){
 if(argc==2 && std::wstring(argv[1])==L"--self-test") {
  try { compile("Flow","cs_5_0"); compile("VS","vs_5_0"); compile("PS","ps_5_0"); std::cout<<"HLSL compute, vertex and pixel shader compilation PASS\n"; return 0; }
  catch(const winrt::hresult_error& e) { std::cerr<<winrt::to_string(e.message())<<"\n"; return 1; }
 }
 std::ofstream log("FG-League-Stats.csv",std::ios::trunc);
 log<<"seconds,capture_fps,present_submit_fps,prediction_submits,average_capture_age_ms,enabled,hud\n";
 try{
  UINT grid=8,target=320;bool preview=false;
  for(int i=1;i<argc;i++){std::wstring a=argv[i];if(a==L"--fast")grid=16;else if(a==L"--quality")grid=4;else if(a==L"--preview")preview=true;else if(a==L"--240")target=240;else if(a==L"--no-hud")hud=false;else throw std::runtime_error("Unknown argument");}
  SetProcessDpiAwarenessContext(DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2);init_apartment(apartment_type::multi_threaded);QueryPerformanceFrequency(&freq);
  std::cout<<"FG UltraFast League V1 | WGC + GPU block flow | "<<grid<<"px grid | target "<<target<<"\n";
  std::cout<<"Open a borderless Practice Tool match at native resolution. Alt-tab to it in the next 20 seconds.\n";
  HWND game=nullptr;double until=now()+20;while(!game&&now()<until){game=findLeague();Sleep(100);}if(!game)throw std::runtime_error("Active League game window not found (not the launcher).");
  if(!GraphicsCaptureSession::IsSupported())throw std::runtime_error("Windows Graphics Capture unsupported.");
  com_ptr<ID3D11Device> dev;com_ptr<ID3D11DeviceContext> ctx;D3D_FEATURE_LEVEL fl{};
  check_hresult(D3D11CreateDevice(nullptr,D3D_DRIVER_TYPE_HARDWARE,nullptr,D3D11_CREATE_DEVICE_BGRA_SUPPORT,nullptr,0,D3D11_SDK_VERSION,dev.put(),&fl,ctx.put()));if(fl<D3D_FEATURE_LEVEL_11_0)throw std::runtime_error("DX11 feature level 11 required.");
  auto dxdev=dev.as<IDXGIDevice>();com_ptr<IDXGIAdapter> adapter;check_hresult(dxdev->GetAdapter(adapter.put()));DXGI_ADAPTER_DESC ad{};check_hresult(adapter->GetDesc(&ad));std::wcout<<L"GPU: "<<ad.Description<<L"\n";
  com_ptr<IDXGIFactory2> factory;check_hresult(adapter->GetParent(__uuidof(IDXGIFactory2),factory.put_void()));
  com_ptr<::IInspectable> wrapped;check_hresult(CreateDirect3D11DeviceFromDXGIDevice(dxdev.get(),wrapped.put()));auto rtdev=wrapped.as<IDirect3DDevice>();
  auto interop=get_activation_factory<GraphicsCaptureItem,IGraphicsCaptureItemInterop>();GraphicsCaptureItem item{nullptr};check_hresult(interop->CreateForWindow(game,guid_of<GraphicsCaptureItem>(),put_abi(item)));
  auto sz=item.Size();if(sz.Width<=0||sz.Height<=0)throw std::runtime_error("Invalid capture size.");UINT width=sz.Width,height=sz.Height;
  RECT rect=bounds(game);if(rect.right-rect.left!=int(width)||rect.bottom-rect.top!=int(height))throw std::runtime_error("Use borderless mode; captured size must equal game client size.");
  auto pool=Direct3D11CaptureFramePool::CreateFreeThreaded(rtdev,DirectXPixelFormat::B8G8R8A8UIntNormalized,2,sz);auto session=pool.CreateCaptureSession(item);session.IsCursorCaptureEnabled(false);
  WNDCLASSW wc{};wc.lpfnWndProc=wndproc;wc.hInstance=GetModuleHandleW(nullptr);wc.lpszClassName=L"FGLeagueV1";wc.hCursor=LoadCursorW(nullptr,MAKEINTRESOURCEW(32512));if(!RegisterClassW(&wc))throw std::runtime_error("Window class registration failed.");
  DWORD ex=WS_EX_TOOLWINDOW|WS_EX_NOACTIVATE|WS_EX_TOPMOST;if(!preview)ex|=WS_EX_LAYERED|WS_EX_TRANSPARENT;
  HWND win=CreateWindowExW(ex,wc.lpszClassName,L"FG League",WS_POPUP,preview?rect.left+30:rect.left,preview?rect.top+30:rect.top,preview?int(width/2):int(width),preview?int(height/2):int(height),nullptr,nullptr,wc.hInstance,nullptr);if(!win)throw std::runtime_error("Presenter window creation failed.");
  if(!preview && !SetLayeredWindowAttributes(win,0,255,LWA_ALPHA))throw std::runtime_error("Click-through window setup failed.");
  for(int id=1;id<=4;++id)if(!RegisterHotKey(win,id,MOD_CONTROL|MOD_ALT|MOD_NOREPEAT,VK_F8+id-1))throw std::runtime_error("Hotkey unavailable: Ctrl+Alt+F8/F9/F10/F11.");
  DXGI_SWAP_CHAIN_DESC1 desc{};desc.Width=width;desc.Height=height;desc.Format=DXGI_FORMAT_B8G8R8A8_UNORM;desc.SampleDesc.Count=1;desc.BufferUsage=DXGI_USAGE_RENDER_TARGET_OUTPUT;desc.BufferCount=2;desc.Scaling=DXGI_SCALING_STRETCH;desc.SwapEffect=DXGI_SWAP_EFFECT_FLIP_SEQUENTIAL;desc.AlphaMode=DXGI_ALPHA_MODE_PREMULTIPLIED;desc.Flags=DXGI_SWAP_CHAIN_FLAG_FRAME_LATENCY_WAITABLE_OBJECT;
  com_ptr<IDXGISwapChain1> swap;check_hresult(factory->CreateSwapChainForComposition(dev.get(),&desc,nullptr,swap.put()));auto swap2=swap.as<IDXGISwapChain2>();check_hresult(swap2->SetMaximumFrameLatency(1));HANDLE ready=swap2->GetFrameLatencyWaitableObject();if(!ready)throw std::runtime_error("Swap chain waitable handle missing.");
  struct Handle {HANDLE h;~Handle(){if(h)CloseHandle(h);}} handle{ready};
  com_ptr<IDCompositionDevice> comp;check_hresult(DCompositionCreateDevice(dxdev.get(),__uuidof(IDCompositionDevice),comp.put_void()));com_ptr<IDCompositionTarget> ct;check_hresult(comp->CreateTargetForHwnd(win,TRUE,ct.put()));com_ptr<IDCompositionVisual> visual;check_hresult(comp->CreateVisual(visual.put()));check_hresult(visual->SetContent(swap.get()));
  if(preview){D2D_MATRIX_3X2_F scale{};scale._11=.5f;scale._22=.5f;check_hresult(visual->SetTransform(scale));}
  check_hresult(ct->SetRoot(visual.get()));check_hresult(comp->Commit());
  auto csblob=compile("Flow","cs_5_0"),vsblob=compile("VS","vs_5_0"),psblob=compile("PS","ps_5_0");com_ptr<ID3D11ComputeShader> cs;com_ptr<ID3D11VertexShader> vs;com_ptr<ID3D11PixelShader> ps;check_hresult(dev->CreateComputeShader(csblob->GetBufferPointer(),csblob->GetBufferSize(),nullptr,cs.put()));check_hresult(dev->CreateVertexShader(vsblob->GetBufferPointer(),vsblob->GetBufferSize(),nullptr,vs.put()));check_hresult(dev->CreatePixelShader(psblob->GetBufferPointer(),psblob->GetBufferSize(),nullptr,ps.put()));
  D3D11_BUFFER_DESC bd{};bd.ByteWidth=sizeof(Config);bd.Usage=D3D11_USAGE_DEFAULT;bd.BindFlags=D3D11_BIND_CONSTANT_BUFFER;com_ptr<ID3D11Buffer> cb;check_hresult(dev->CreateBuffer(&bd,nullptr,cb.put()));
  D3D11_SAMPLER_DESC sd{};sd.Filter=D3D11_FILTER_MIN_MAG_LINEAR_MIP_POINT;sd.AddressU=sd.AddressV=sd.AddressW=D3D11_TEXTURE_ADDRESS_CLAMP;sd.ComparisonFunc=D3D11_COMPARISON_NEVER;sd.MaxAnisotropy=1;sd.MaxLOD=D3D11_FLOAT32_MAX;com_ptr<ID3D11SamplerState> sampler;check_hresult(dev->CreateSamplerState(&sd,sampler.put()));
  D3D11_TEXTURE2D_DESC td{};td.Width=width;td.Height=height;td.MipLevels=td.ArraySize=1;td.Format=DXGI_FORMAT_B8G8R8A8_UNORM;td.SampleDesc.Count=1;td.Usage=D3D11_USAGE_DEFAULT;td.BindFlags=D3D11_BIND_SHADER_RESOURCE;
  Texture frames[2];for(auto& f:frames){check_hresult(dev->CreateTexture2D(&td,nullptr,f.tex.put()));check_hresult(dev->CreateShaderResourceView(f.tex.get(),nullptr,f.srv.put()));}
  UINT gw=(width+grid-1)/grid,gh=(height+grid-1)/grid;td.Width=gw;td.Height=gh;td.Format=DXGI_FORMAT_R16G16B16A16_FLOAT;td.BindFlags=D3D11_BIND_SHADER_RESOURCE|D3D11_BIND_UNORDERED_ACCESS;Texture flow;check_hresult(dev->CreateTexture2D(&td,nullptr,flow.tex.put()));check_hresult(dev->CreateShaderResourceView(flow.tex.get(),nullptr,flow.srv.put()));com_ptr<ID3D11UnorderedAccessView> uav;check_hresult(dev->CreateUnorderedAccessView(flow.tex.get(),nullptr,uav.put()));float zero[4]{};ctx->ClearUnorderedAccessViewFloat(uav.get(),zero);
  com_ptr<ID3D11Texture2D> back;check_hresult(swap->GetBuffer(0,__uuidof(ID3D11Texture2D),back.put_void()));com_ptr<ID3D11RenderTargetView> rtv;check_hresult(dev->CreateRenderTargetView(back.get(),nullptr,rtv.put()));
  D3D11_VIEWPORT vp{0,0,float(width),float(height),0,1};ctx->RSSetViewports(1,&vp);ctx->IASetPrimitiveTopology(D3D11_PRIMITIVE_TOPOLOGY_TRIANGLELIST);ctx->VSSetShader(vs.get(),nullptr,0);ctx->PSSetShader(ps.get(),nullptr,0);auto cbuf=cb.get();ctx->PSSetConstantBuffers(0,1,&cbuf);ctx->CSSetConstantBuffers(0,1,&cbuf);auto samp=sampler.get();ctx->PSSetSamplers(0,1,&samp);
  std::cout<<"Ctrl+Alt+F8 stop | F9 toggle prediction | F10 toggle HUD | F11 hide/show (same modifiers)\n";session.StartCapture();
  int curIndex=0;bool have=false,valid=false,shown=false;double latest=0,interval=.0167,begin=now(),report=begin,next=begin,ageSum=0;unsigned captures=0,presents=0,predictions=0;
  ID3D11ShaderResourceView* nullSrvs[3]{};ID3D11UnorderedAccessView* nullUav=nullptr;ID3D11RenderTargetView* nullRtv=nullptr;
  while(pump()&&IsWindow(game)){
   bool active=GetForegroundWindow()==game&&!IsIconic(game)&&visible;
   if(!active){if(shown){ShowWindow(win,SW_HIDE);shown=false;}have=valid=false;Sleep(10);continue;}
   RECT r=bounds(game);if(r.right-r.left!=int(width)||r.bottom-r.top!=int(height))throw std::runtime_error("Game resized; restart FG.");
   if(!preview&&(r.left!=rect.left||r.top!=rect.top)){SetWindowPos(win,HWND_TOPMOST,r.left,r.top,width,height,SWP_NOACTIVATE);rect=r;}
   Direct3D11CaptureFrame frame{nullptr};for(int k=0;k<4;k++){auto f=pool.TryGetNextFrame();if(!f)break;if(frame)frame.Close();frame=std::move(f);}
   if(frame){auto csiz=frame.ContentSize();if(csiz.Width!=int(width)||csiz.Height!=int(height))throw std::runtime_error("Capture size changed; restart FG.");auto surf=frame.Surface();auto access=surf.as<Access>();com_ptr<ID3D11Texture2D> input;check_hresult(access->GetInterface(__uuidof(ID3D11Texture2D),input.put_void()));
    double stamp=double(frame.SystemRelativeTime().count())/1e7;double t=now();if(stamp<=0||stamp>t+.005||stamp<t-2)stamp=t;
    if(!have||stamp>latest){int prevIndex=curIndex;curIndex=have?1-curIndex:0;ctx->PSSetShaderResources(0,3,nullSrvs);ctx->CSSetShaderResources(0,3,nullSrvs);ctx->CopyResource(frames[curIndex].tex.get(),input.get());
     double dt=stamp-latest;valid=have&&dt>=.001&&dt<=.1;if(valid){interval=dt;Config cfg{width,height,grid,UINT(hud),0,1,{0,0}};ctx->UpdateSubresource(cb.get(),0,nullptr,&cfg,0,0);ID3D11ShaderResourceView* views[]{frames[curIndex].srv.get(),frames[prevIndex].srv.get()};ctx->CSSetShader(cs.get(),nullptr,0);ctx->CSSetShaderResources(0,2,views);auto u=uav.get();ctx->CSSetUnorderedAccessViews(0,1,&u,nullptr);ctx->Dispatch((gw+7)/8,(gh+7)/8,1);ctx->CSSetUnorderedAccessViews(0,1,&nullUav,nullptr);ctx->CSSetShaderResources(0,3,nullSrvs);}
     latest=stamp;have=true;captures++;
    }frame.Close();
   }
   if(!have){Sleep(1);continue;}
   double t=now();if(t<next){Sleep(0);continue;}
   if(WaitForSingleObject(ready,0)!=WAIT_OBJECT_0){Sleep(0);continue;}
   t=now();double age=std::max(0.,t-latest);float factor=prediction_factor(age,interval,valid,enabled);Config cfg{width,height,grid,UINT(hud),factor,1,{0,0}};ctx->UpdateSubresource(cb.get(),0,nullptr,&cfg,0,0);ID3D11ShaderResourceView* views[]{frames[curIndex].srv.get(),nullptr,flow.srv.get()};ctx->PSSetShaderResources(0,3,views);auto rv=rtv.get();ctx->OMSetRenderTargets(1,&rv,nullptr);ctx->Draw(3,0);ctx->OMSetRenderTargets(1,&nullRtv,nullptr);ctx->PSSetShaderResources(0,3,nullSrvs);HRESULT hr=swap->Present(0,0);check_hresult(hr);
   if(!shown){ShowWindow(win,SW_SHOWNOACTIVATE);shown=true;}presents++;predictions+=factor>0;ageSum+=age*1000;next+=1./target;if(next<t)next=t+1./target;
   if(t-report>=1){double elapsed=t-report;double cap=captures/elapsed,out=presents/elapsed,mean=presents?ageSum/presents:0;std::cout<<std::fixed<<std::setprecision(1)<<"Capture "<<cap<<" | submit "<<out<<" | predicted "<<predictions<<" | age "<<mean<<" ms | FG "<<enabled<<"\n";log<<t-begin<<','<<cap<<','<<out<<','<<predictions<<','<<mean<<','<<enabled<<','<<hud<<'\n';log.flush();captures=presents=predictions=0;ageSum=0;report=t;}
  }
  session.Close();pool.Close();DestroyWindow(win);return 0;
 }catch(const winrt::hresult_error& e){std::cerr<<"Windows error 0x"<<std::hex<<uint32_t(e.code().value)<<": "<<winrt::to_string(e.message())<<"\n";return 1;}catch(const std::exception& e){std::cerr<<e.what()<<"\n";return 1;}
}
