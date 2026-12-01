#define WIN32_LEAN_AND_MEAN
#define NOMINMAX
#include <windows.h>
#include <wrl/client.h>
#include <d3d11.h>
#include <dxgi1_5.h>
#include <d3dcompiler.h>
#include <cuda.h>
#include <cuda_runtime.h>
#include <cuda_d3d11_interop.h>
#include <NvInfer.h>
#include <nvFBC.h>
#include <nvFBCCuda.h>
#include <atomic>
#include <algorithm>
#include <array>
#include <chrono>
#include <cmath>
#include <filesystem>
#include <fstream>
#include <functional>
#include <iostream>
#include <memory>
#include <mutex>
#include <stdexcept>
#include <string>
#include <thread>
#include <vector>
using Microsoft::WRL::ComPtr;
using Clock=std::chrono::steady_clock;
static std::atomic<bool> run{true};
static std::atomic<long long> mx{0},my{0};
static std::atomic<int> latest{-1};
static std::string failure;
static void hr(HRESULT h,const char* s){if(FAILED(h))throw std::runtime_error(std::string(s)+" HRESULT "+std::to_string((unsigned)h));}
static void cu(CUresult h,const char* s){if(h!=CUDA_SUCCESS)throw std::runtime_error(std::string(s)+" CUDA driver "+std::to_string(h));}
static void ck(cudaError_t h,const char* s){if(h!=cudaSuccess)throw std::runtime_error(std::string(s)+": "+cudaGetErrorString(h));}
static void fc(NVFBCRESULT h,const char* s){if(h!=NVFBC_SUCCESS)throw std::runtime_error(std::string(s)+" NvFBC "+std::to_string(h));}
static LRESULT CALLBACK proc(HWND h,UINT m,WPARAM w,LPARAM l){
 if(m==WM_INPUT){RAWINPUT r{};UINT n=sizeof(r);if(GetRawInputData((HRAWINPUT)l,RID_INPUT,&r,&n,sizeof(RAWINPUTHEADER))!=UINT(-1)&&r.header.dwType==RIM_TYPEMOUSE&&!(r.data.mouse.usFlags&MOUSE_MOVE_ABSOLUTE)){mx.fetch_add(r.data.mouse.lLastX);my.fetch_add(r.data.mouse.lLastY);}return DefWindowProcW(h,m,w,l);}
 if(m==WM_CLOSE||m==WM_HOTKEY){run=false;return 0;}if(m==WM_NCHITTEST)return HTTRANSPARENT;return DefWindowProcW(h,m,w,l);
}
__global__ void convert(const uchar4* src,int pitch,int w,int h,uchar4* dst){
 int x=blockIdx.x*blockDim.x+threadIdx.x,y=blockIdx.y*blockDim.y+threadIdx.y;if(x<w&&y<h){uchar4 p=src[y*pitch+x];dst[y*w+x]=make_uchar4(p.z,p.y,p.x,255);}
}
__global__ void prep(const uchar4* src,int w,int h,float* dst,int iw,int ih){
 int x=blockIdx.x*blockDim.x+threadIdx.x,y=blockIdx.y*blockDim.y+threadIdx.y;if(x>=iw||y>=ih)return;
 float fx=fmaxf(0.f,fminf(w-1.f,(x+.5f)*w/iw-.5f)),fy=fmaxf(0.f,fminf(h-1.f,(y+.5f)*h/ih-.5f));
 int x0=int(fx),y0=int(fy),x1=min(x0+1,w-1),y1=min(y0+1,h-1);float a=fx-x0,b=fy-y0;
 uchar4 p=src[y0*w+x0],q=src[y0*w+x1],r=src[y1*w+x0],s=src[y1*w+x1];
 float t[4]={(1-a)*(1-b),a*(1-b),(1-a)*b,a*b};
 float c[3]={t[0]*p.x+t[1]*q.x+t[2]*r.x+t[3]*s.x,t[0]*p.y+t[1]*q.y+t[2]*r.y+t[3]*s.y,t[0]*p.z+t[1]*q.z+t[2]*r.z+t[3]*s.z};
 const float mean[3]={.485f,.456f,.406f},sd[3]={.229f,.224f,.225f};for(int k=0;k<3;k++)dst[k*iw*ih+y*iw+x]=(c[k]/255.f-mean[k])/sd[k];
}
struct Logger:nvinfer1::ILogger{void log(Severity s,const char* m)noexcept override{if(s<=Severity::kWARNING)std::cerr<<m<<'\n';}};
struct Trt{
 Logger logger;std::unique_ptr<nvinfer1::IRuntime> rt;std::unique_ptr<nvinfer1::ICudaEngine> engine;std::unique_ptr<nvinfer1::IExecutionContext> ctx;
 std::string input,output;int iw=518,ih=518,dw=0,dh=0;
 explicit Trt(const std::filesystem::path& p){
  std::ifstream f(p,std::ios::binary|std::ios::ate);if(!f||f.tellg()<=0)throw std::runtime_error("Missing depth.engine");std::vector<char>b((size_t)f.tellg());f.seekg(0);f.read(b.data(),b.size());if(!f)throw std::runtime_error("Engine read failed");
  rt.reset(nvinfer1::createInferRuntime(logger));if(!rt)throw std::runtime_error("TRT runtime");engine.reset(rt->deserializeCudaEngine(b.data(),b.size()));if(!engine||engine->getNbIOTensors()!=2)throw std::runtime_error("Expected one input and output");
  ctx.reset(engine->createExecutionContext());if(!ctx)throw std::runtime_error("TRT context");
  for(int i=0;i<2;i++){const char* n=engine->getIOTensorName(i);if(engine->getTensorDataType(n)!=nvinfer1::DataType::kFLOAT||engine->getTensorFormat(n)!=nvinfer1::TensorFormat::kLINEAR||engine->getTensorLocation(n)!=nvinfer1::TensorLocation::kDEVICE)throw std::runtime_error("Expected FP32 linear device tensors");
   if(engine->getTensorIOMode(n)==nvinfer1::TensorIOMode::kINPUT){input=n;auto d=engine->getTensorShape(n);if(d.nbDims!=4)throw std::runtime_error("Invalid model input rank");if(d.d[2]>0)ih=(int)d.d[2];if(d.d[3]>0)iw=(int)d.d[3];if(!ctx->setInputShape(n,nvinfer1::Dims4{1,3,ih,iw}))throw std::runtime_error("Model input shape rejected");}else output=n;
  }
  if(input.empty()||output.empty())throw std::runtime_error("Missing depth I/O");auto d=ctx->getTensorShape(output.c_str());if(d.nbDims<2||d.nbDims>4)throw std::runtime_error("Invalid depth rank");for(int j=0;j<d.nbDims-2;j++)if(d.d[j]!=1)throw std::runtime_error("Expected single depth channel");dh=(int)d.d[d.nbDims-2];dw=(int)d.d[d.nbDims-1];
  if(iw<1||ih<1||dw<1||dh<1||iw>2048||ih>2048||dw>2048||dh>2048)throw std::runtime_error("Unresolved model dimensions");
 }
};
struct Slot{std::mutex lock;ComPtr<ID3D11Texture2D> color,depth;ComPtr<ID3D11ShaderResourceView> cv,dv;long long x=0,y=0;Clock::time_point stamp;};
struct Presenter{
 ComPtr<ID3D11Device> dev;ComPtr<ID3D11DeviceContext> ctx;ComPtr<IDXGISwapChain2> swap;ComPtr<ID3D11RenderTargetView> rtv;ComPtr<ID3D11DepthStencilView>dsv;
 ComPtr<ID3D11VertexShader> base,scene;ComPtr<ID3D11GeometryShader> gs;ComPtr<ID3D11PixelShader> ps;ComPtr<ID3D11SamplerState> sm;ComPtr<ID3D11RasterizerState> rs;ComPtr<ID3D11DepthStencilState> on,off;ComPtr<ID3D11Buffer> cb;
 std::array<Slot,2> slots;int w,h;UINT flags=0;HANDLE wait=nullptr;
 Presenter(HWND win,int width,int height,const std::filesystem::path& shader):w(width),h(height){
  D3D_FEATURE_LEVEL level=D3D_FEATURE_LEVEL_11_0;hr(D3D11CreateDevice(nullptr,D3D_DRIVER_TYPE_HARDWARE,nullptr,D3D11_CREATE_DEVICE_BGRA_SUPPORT,&level,1,D3D11_SDK_VERSION,&dev,nullptr,&ctx),"DX11 device");
  ComPtr<IDXGIDevice> dx;hr(dev.As(&dx),"DXGI device");ComPtr<IDXGIAdapter> ad;hr(dx->GetAdapter(&ad),"adapter");ComPtr<IDXGIFactory2> f;hr(ad->GetParent(IID_PPV_ARGS(&f)),"factory");ComPtr<IDXGIFactory5> f5;BOOL tear=FALSE;if(SUCCEEDED(f.As(&f5)))f5->CheckFeatureSupport(DXGI_FEATURE_PRESENT_ALLOW_TEARING,&tear,sizeof(tear));
  DXGI_SWAP_CHAIN_DESC1 sd{};sd.Width=w;sd.Height=h;sd.Format=DXGI_FORMAT_R8G8B8A8_UNORM;sd.SampleDesc.Count=1;sd.BufferUsage=DXGI_USAGE_RENDER_TARGET_OUTPUT;sd.BufferCount=2;sd.SwapEffect=DXGI_SWAP_EFFECT_FLIP_DISCARD;sd.Scaling=DXGI_SCALING_STRETCH;sd.AlphaMode=DXGI_ALPHA_MODE_IGNORE;sd.Flags=DXGI_SWAP_CHAIN_FLAG_FRAME_LATENCY_WAITABLE_OBJECT|(tear?DXGI_SWAP_CHAIN_FLAG_ALLOW_TEARING:0);flags=tear?DXGI_PRESENT_ALLOW_TEARING:0;
  ComPtr<IDXGISwapChain1>s;hr(f->CreateSwapChainForHwnd(dev.Get(),win,&sd,nullptr,nullptr,&s),"swap");hr(s.As(&swap),"swap2");hr(swap->SetMaximumFrameLatency(1),"max latency");wait=swap->GetFrameLatencyWaitableObject();if(!wait)throw std::runtime_error("Swap wait handle");
  ComPtr<ID3D11Texture2D>b;hr(swap->GetBuffer(0,IID_PPV_ARGS(&b)),"backbuffer");hr(dev->CreateRenderTargetView(b.Get(),nullptr,&rtv),"RTV");
  D3D11_TEXTURE2D_DESC z{};z.Width=w;z.Height=h;z.MipLevels=z.ArraySize=1;z.Format=DXGI_FORMAT_D32_FLOAT;z.SampleDesc.Count=1;z.BindFlags=D3D11_BIND_DEPTH_STENCIL;ComPtr<ID3D11Texture2D> depth;hr(dev->CreateTexture2D(&z,nullptr,&depth),"zbuffer");hr(dev->CreateDepthStencilView(depth.Get(),nullptr,&dsv),"DSV");
  auto compile=[&](const char* entry,const char* target){ComPtr<ID3DBlob>a,e;auto r=D3DCompileFromFile(shader.c_str(),nullptr,D3D_COMPILE_STANDARD_FILE_INCLUDE,entry,target,D3DCOMPILE_OPTIMIZATION_LEVEL3,0,&a,&e);if(FAILED(r))throw std::runtime_error(e?std::string((char*)e->GetBufferPointer(),e->GetBufferSize()):"Shader compile");return a;};
  auto a=compile("baseVS","vs_5_0");hr(dev->CreateVertexShader(a->GetBufferPointer(),a->GetBufferSize(),nullptr,&base),"base VS");a=compile("sceneVS","vs_5_0");hr(dev->CreateVertexShader(a->GetBufferPointer(),a->GetBufferSize(),nullptr,&scene),"mesh VS");a=compile("sceneGS","gs_5_0");hr(dev->CreateGeometryShader(a->GetBufferPointer(),a->GetBufferSize(),nullptr,&gs),"GS");a=compile("pixel","ps_5_0");hr(dev->CreatePixelShader(a->GetBufferPointer(),a->GetBufferSize(),nullptr,&ps),"PS");
  D3D11_SAMPLER_DESC ss{};ss.Filter=D3D11_FILTER_MIN_MAG_MIP_LINEAR;ss.AddressU=ss.AddressV=ss.AddressW=D3D11_TEXTURE_ADDRESS_CLAMP;ss.MaxLOD=D3D11_FLOAT32_MAX;ss.ComparisonFunc=D3D11_COMPARISON_NEVER;hr(dev->CreateSamplerState(&ss,&sm),"sampler");D3D11_RASTERIZER_DESC r{};r.FillMode=D3D11_FILL_SOLID;r.CullMode=D3D11_CULL_NONE;r.DepthClipEnable=TRUE;hr(dev->CreateRasterizerState(&r,&rs),"raster");
  D3D11_DEPTH_STENCIL_DESC d{};d.DepthEnable=FALSE;d.DepthWriteMask=D3D11_DEPTH_WRITE_MASK_ZERO;d.DepthFunc=D3D11_COMPARISON_ALWAYS;hr(dev->CreateDepthStencilState(&d,&off),"depth off");d.DepthEnable=TRUE;d.DepthWriteMask=D3D11_DEPTH_WRITE_MASK_ALL;d.DepthFunc=D3D11_COMPARISON_LESS_EQUAL;hr(dev->CreateDepthStencilState(&d,&on),"depth on");
  D3D11_BUFFER_DESC c{};c.ByteWidth=32;c.Usage=D3D11_USAGE_DEFAULT;c.BindFlags=D3D11_BIND_CONSTANT_BUFFER;hr(dev->CreateBuffer(&c,nullptr,&cb),"CB");
 }
 ~Presenter(){if(wait)CloseHandle(wait);}
 void tex(int w,int h,DXGI_FORMAT fmt,ComPtr<ID3D11Texture2D>&t,ComPtr<ID3D11ShaderResourceView>&v){D3D11_TEXTURE2D_DESC d{};d.Width=w;d.Height=h;d.MipLevels=d.ArraySize=1;d.Format=fmt;d.SampleDesc.Count=1;d.BindFlags=D3D11_BIND_SHADER_RESOURCE;hr(dev->CreateTexture2D(&d,nullptr,&t),"GPU texture");hr(dev->CreateShaderResourceView(t.Get(),nullptr,&v),"SRV");}
 bool draw(double scale){int i=latest.load(std::memory_order_acquire);if(i<0)return false;auto&s=slots[i];std::unique_lock<std::mutex> l(s.lock,std::try_to_lock);if(!l.owns_lock())return false;
  float y=std::clamp(float(mx.load()-s.x)*float(scale*.01745329252),-.12f,.12f),p=std::clamp(float(my.load()-s.y)*float(scale*.01745329252),-.12f,.12f);if(Clock::now()-s.stamp>std::chrono::milliseconds(100))y=p=0;
  float c[8]={y,p,1.f,float(h)/w,160,90,0,0};ctx->UpdateSubresource(cb.Get(),0,nullptr,c,0,0);
  ID3D11RenderTargetView* r=rtv.Get();ctx->OMSetRenderTargets(1,&r,dsv.Get());ctx->ClearDepthStencilView(dsv.Get(),D3D11_CLEAR_DEPTH,1,0);D3D11_VIEWPORT vp{0,0,float(w),float(h),0,1};ctx->RSSetViewports(1,&vp);ctx->RSSetState(rs.Get());ctx->IASetPrimitiveTopology(D3D11_PRIMITIVE_TOPOLOGY_TRIANGLELIST);
  ID3D11ShaderResourceView* v[]={s.cv.Get(),s.dv.Get()};ID3D11SamplerState* m=sm.Get();ID3D11Buffer* b=cb.Get();ctx->VSSetConstantBuffers(0,1,&b);ctx->VSSetShaderResources(0,2,v);ctx->VSSetSamplers(0,1,&m);ctx->PSSetShaderResources(0,1,v);ctx->PSSetSamplers(0,1,&m);ctx->PSSetShader(ps.Get(),nullptr,0);
  ctx->OMSetDepthStencilState(off.Get(),0);ctx->VSSetShader(base.Get(),nullptr,0);ctx->GSSetShader(nullptr,nullptr,0);ctx->Draw(3,0);
  if(y||p){ctx->OMSetDepthStencilState(on.Get(),0);ctx->VSSetShader(scene.Get(),nullptr,0);ctx->GSSetShader(gs.Get(),nullptr,0);ctx->Draw(160*90*6,0);}
  ID3D11ShaderResourceView* nil[2]{};ctx->VSSetShaderResources(0,2,nil);ctx->PSSetShaderResources(0,1,nil);hr(swap->Present(0,flags),"Present");return true;
 }
};
struct Resources{
 HMODULE dll=nullptr;NvFBCCuda*fbc=nullptr;CUdeviceptr grab=0;uchar4*rgba=nullptr;float*input=nullptr,*depth=nullptr;cudaStream_t stream=nullptr;cudaGraphicsResource* res[2][2]{};
 ~Resources(){if(stream)cudaStreamSynchronize(stream);for(auto&pair:res)for(auto*r:pair)if(r)cudaGraphicsUnregisterResource(r);if(rgba)cudaFree(rgba);if(input)cudaFree(input);if(depth)cudaFree(depth);if(stream)cudaStreamDestroy(stream);if(grab)cuMemFree(grab);if(fbc)fbc->NvFBCCudaRelease();if(dll)FreeLibrary(dll);}
};
static void capture(Presenter& p,std::filesystem::path model){
 try{Resources a;cu(cuInit(0),"CUDA init");a.dll=LoadLibraryExW(L"NvFBC64.dll",nullptr,LOAD_LIBRARY_SEARCH_SYSTEM32);if(!a.dll)throw std::runtime_error("Missing NvFBC64.dll");
 auto create=reinterpret_cast<NvFBC_CreateFunctionExType>(GetProcAddress(a.dll,"NvFBC_CreateEx"));if(!create)throw std::runtime_error("Missing NvFBC_CreateEx");
 NvFBCCreateParams cp{};cp.dwVersion=NVFBC_CREATE_PARAMS_VER;cp.dwInterfaceType=NVFBC_SHARED_CUDA;cp.dwAdapterIdx=0;fc(create(&cp),"NvFBC CUDA create");a.fbc=reinterpret_cast<NvFBCCuda*>(cp.pNvFBC);if(!a.fbc)throw std::runtime_error("Null NvFBC session");
 CUcontext cc=nullptr;cu(cuCtxGetCurrent(&cc),"capture CUDA context");if(!cc)throw std::runtime_error("NvFBC has no current CUDA context");CUdevice dev;cu(cuCtxGetDevice(&dev),"CUDA GPU");ComPtr<IDXGIDevice>dx;hr(p.dev.As(&dx),"interop DXGI device");ComPtr<IDXGIAdapter>ad;hr(dx->GetAdapter(&ad),"interop adapter");int ordinal=-1;ck(cudaD3D11GetDevice(&ordinal,ad.Get()),"DX11 CUDA GPU");if(ordinal!=dev)throw std::runtime_error("NvFBC/DX11 GPU mismatch");
 NVFBC_CUDA_SETUP_PARAMS setup{};setup.dwVersion=NVFBC_CUDA_SETUP_PARAMS_VER;fc(a.fbc->NvFBCCudaSetup(&setup),"NvFBC CUDA setup");
 NvU32 max=0;fc(a.fbc->NvFBCCudaGetMaxBufferSize(&max),"capture buffer size");if(!max)throw std::runtime_error("Empty capture buffer");cu(cuMemAlloc(&a.grab,max),"capture memory");
 Trt t(model);ck(cudaStreamCreateWithFlags(&a.stream,cudaStreamNonBlocking),"stream");ck(cudaMalloc((void**)&a.input,size_t(t.iw)*t.ih*12),"input memory");ck(cudaMalloc((void**)&a.depth,size_t(t.dw)*t.dh*4),"output memory");if(!t.ctx->setTensorAddress(t.input.c_str(),a.input)||!t.ctx->setTensorAddress(t.output.c_str(),a.depth))throw std::runtime_error("TRT bind");
 int w=0,h=0,next=0;while(run){
  NvFBCFrameGrabInfo info{};NVFBC_CUDA_GRAB_FRAME_PARAMS g{};g.dwVersion=NVFBC_CUDA_GRAB_FRAME_PARAMS_VER;g.pCUDADeviceBuffer=reinterpret_cast<void*>(a.grab);g.pNvFBCFrameGrabInfo=&info;g.dwFlags=NVFBC_TOCUDA_WAIT_WITH_TIMEOUT;g.dwWaitTime=16;
  auto x=mx.load(),y=my.load();auto stamp=Clock::now();fc(a.fbc->NvFBCCudaGrabFrame(&g),"capture");if(info.bProtectedContent||info.bMustRecreate)throw std::runtime_error("Protected content or invalidated capture session; stopping");
  if(!info.dwWidth||!info.dwHeight||info.dwBufferWidth<info.dwWidth||size_t(info.dwBufferWidth)*info.dwHeight*4>max)throw std::runtime_error("Invalid capture pitch");
  if(!w){w=info.dwWidth;h=info.dwHeight;ck(cudaMalloc((void**)&a.rgba,size_t(w)*h*4),"color memory");for(int i=0;i<2;i++){auto&s=p.slots[i];p.tex(w,h,DXGI_FORMAT_R8G8B8A8_UNORM,s.color,s.cv);p.tex(t.dw,t.dh,DXGI_FORMAT_R32_FLOAT,s.depth,s.dv);ck(cudaGraphicsD3D11RegisterResource(&a.res[i][0],s.color.Get(),cudaGraphicsRegisterFlagsNone),"color register");ck(cudaGraphicsD3D11RegisterResource(&a.res[i][1],s.depth.Get(),cudaGraphicsRegisterFlagsNone),"depth register");}}
  if(w!=(int)info.dwWidth||h!=(int)info.dwHeight)throw std::runtime_error("Display changed; restart");
  dim3 block(16,16);convert<<<dim3((w+15)/16,(h+15)/16),block,0,a.stream>>>((const uchar4*)a.grab,info.dwBufferWidth,w,h,a.rgba);prep<<<dim3((t.iw+15)/16,(t.ih+15)/16),block,0,a.stream>>>(a.rgba,w,h,a.input,t.iw,t.ih);ck(cudaGetLastError(),"preprocess");if(!t.ctx->enqueueV3(a.stream))throw std::runtime_error("TRT inference");
  auto&s=p.slots[next];{std::unique_lock<std::mutex> l(s.lock);ck(cudaGraphicsMapResources(2,a.res[next],a.stream),"interop map");cudaArray_t c=nullptr,d=nullptr;ck(cudaGraphicsSubResourceGetMappedArray(&c,a.res[next][0],0,0),"color map");ck(cudaGraphicsSubResourceGetMappedArray(&d,a.res[next][1],0,0),"depth map");ck(cudaMemcpy2DToArrayAsync(c,0,0,a.rgba,w*4,w*4,h,cudaMemcpyDeviceToDevice,a.stream),"color transfer");ck(cudaMemcpy2DToArrayAsync(d,0,0,a.depth,t.dw*4,t.dw*4,t.dh,cudaMemcpyDeviceToDevice,a.stream),"depth transfer");ck(cudaGraphicsUnmapResources(2,a.res[next],a.stream),"interop unmap");ck(cudaStreamSynchronize(a.stream),"snapshot ready");s.x=x;s.y=y;s.stamp=stamp;latest.store(next,std::memory_order_release);}next=1-next;
 }
 }catch(const std::exception&e){failure=e.what();run=false;}
}
// The GPU-dependent imports are delay-loaded, so CPU-only CI can run real shader validation.
static void checkDriverLibraries(){
 HMODULE driver=LoadLibraryExW(L"nvcuda.dll",nullptr,LOAD_LIBRARY_SEARCH_SYSTEM32);
 if(!driver)throw std::runtime_error("NVIDIA CUDA driver unavailable. Install a supported NVIDIA display driver. Win32 "+std::to_string(GetLastError()));
 // Retain successful modules for the process lifetime so delay imports resolve normally.
 HMODULE infer=LoadLibraryExW(L"nvinfer_10.dll",nullptr,LOAD_LIBRARY_SEARCH_APPLICATION_DIR|LOAD_LIBRARY_SEARCH_SYSTEM32);
 if(!infer)throw std::runtime_error("TensorRT or one of its DLL dependencies is missing. Win32 "+std::to_string(GetLastError()));
}
static int validateShaders(){
 wchar_t exe[32768]{};
 if(!GetModuleFileNameW(nullptr,exe,32768))return 1;
 auto file=std::filesystem::path(exe).parent_path()/L"scene.hlsl";
 const char* entries[]={"baseVS","sceneVS","sceneGS","pixel"};
 const char* targets[]={"vs_5_0","vs_5_0","gs_5_0","ps_5_0"};
 for(int i=0;i<4;++i){
  ComPtr<ID3DBlob> code,errors;
  HRESULT result=D3DCompileFromFile(file.c_str(),nullptr,D3D_COMPILE_STANDARD_FILE_INCLUDE,entries[i],targets[i],D3DCOMPILE_OPTIMIZATION_LEVEL3,0,&code,&errors);
  if(FAILED(result)){std::cerr<<"Shader "<<entries[i]<<" failed: ";if(errors)std::cerr.write((const char*)errors->GetBufferPointer(),errors->GetBufferSize());std::cerr<<'\n';return 1;}
  std::cout<<"Shader "<<entries[i]<<" passed\n";
 }
 return 0;
}
int wmain(int argc,wchar_t**argv){
 if(argc>1&&std::wstring(argv[1])==L"--validate-shaders")return validateShaders();
 if(argc>1&&std::wstring(argv[1])==L"--version"){std::cout<<"FG Scene3D live experimental 1.1\n";return 0;}
 if(argc<2){std::cerr<<"Use Start-FG.cmd (F10 stops).\n";return 2;}
 HWND win=nullptr;std::thread worker;
 try{checkDriverLibraries();double hz=argc>2?std::stod(argv[2]):320,deg=argc>3?std::stod(argv[3]):.033;if(!std::isfinite(hz)||hz<30||hz>1000||!std::isfinite(deg)||deg<=0||deg>1)throw std::runtime_error("Invalid Hz/sensitivity");
 SetProcessDpiAwarenessContext(DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2);auto inst=GetModuleHandleW(nullptr);WNDCLASSW wc{};wc.lpfnWndProc=proc;wc.hInstance=inst;wc.lpszClassName=L"FGScene3D";if(!RegisterClassW(&wc))throw std::runtime_error("Register window");int w=GetSystemMetrics(SM_CXSCREEN),h=GetSystemMetrics(SM_CYSCREEN);win=CreateWindowExW(WS_EX_TOPMOST|WS_EX_NOACTIVATE|WS_EX_TOOLWINDOW|WS_EX_TRANSPARENT,wc.lpszClassName,L"FG Scene3D",WS_POPUP,0,0,w,h,nullptr,nullptr,inst,nullptr);if(!win)throw std::runtime_error("Create window");
 if(!SetWindowDisplayAffinity(win,WDA_EXCLUDEFROMCAPTURE))throw std::runtime_error("Cannot request capture exclusion");RAWINPUTDEVICE rid{1,2,RIDEV_INPUTSINK,win};if(!RegisterRawInputDevices(&rid,1,sizeof(rid)))throw std::runtime_error("Raw input registration");if(!RegisterHotKey(win,1,MOD_NOREPEAT,VK_F10))throw std::runtime_error("F10 registration");
 wchar_t exe[32768]{};if(!GetModuleFileNameW(nullptr,exe,32768))throw std::runtime_error("Executable path");Presenter p(win,w,h,std::filesystem::path(exe).parent_path()/L"scene.hlsl");worker=std::thread(capture,std::ref(p),std::filesystem::path(argv[1]));
 try{auto period=std::chrono::duration_cast<Clock::duration>(std::chrono::duration<double>(1/hz));auto due=Clock::now();bool shown=false;while(run){MSG m{};while(PeekMessageW(&m,nullptr,0,0,PM_REMOVE)){TranslateMessage(&m);DispatchMessageW(&m);}if(!run)break;if(latest.load()<0){Sleep(1);continue;}if(!shown){ShowWindow(win,SW_SHOWNOACTIVATE);shown=true;due=Clock::now();}
 if(Clock::now()<due||WaitForSingleObject(p.wait,0)!=WAIT_OBJECT_0){Sleep(0);continue;}p.draw(deg);due+=period;auto now=Clock::now();if(due<now-period)due=now+period;
 }}catch(...){run=false;worker.join();throw;}
 run=false;worker.join();UnregisterHotKey(win,1);DestroyWindow(win);win=nullptr;if(!failure.empty())throw std::runtime_error(failure);return 0;
 }catch(const std::exception&e){run=false;if(worker.joinable())worker.join();if(win)DestroyWindow(win);std::cerr<<"Stopped: "<<e.what()<<'\n';MessageBoxA(nullptr,e.what(),"FG Scene3D",MB_ICONERROR);return 1;}
}
