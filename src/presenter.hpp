#pragma once
#include <windows.h>
#include <d3d12.h>
#include <dxgi1_6.h>
#include <d3dcompiler.h>
#include <wrl/client.h>
#include <stdexcept>
#include <string>
#include <climits>
#include <filesystem>
#include <cstdio>
#include <utility>
namespace fg {
using Microsoft::WRL::ComPtr;
inline void hr(HRESULT r,const char* op){if(FAILED(r)){char b[40];std::snprintf(b,sizeof b," 0x%08lx",static_cast<unsigned long>(r));throw std::runtime_error(std::string(op)+b);}}
struct Handle {HANDLE h=nullptr;~Handle(){if(h&&h!=INVALID_HANDLE_VALUE)CloseHandle(h);}Handle()=default;Handle(const Handle&)=delete;Handle& operator=(const Handle&)=delete;};
struct Params {UINT w,h,rawPitch,flowPitch,gw,gh,hasFlow,pad;float alpha,focal,pastYaw,pastPitch,liveYaw,livePitch,residualLimit,pad2;};
static_assert(sizeof(Params)==64,"Shader constants ABI");
class Presenter {
    ComPtr<IDXGIFactory4> factory;ComPtr<ID3D12Device> dev;ComPtr<ID3D12CommandQueue> queue;ComPtr<IDXGISwapChain3> swap;
    ComPtr<ID3D12DescriptorHeap> rtvHeap;ComPtr<ID3D12Resource> back[2];ComPtr<ID3D12CommandAllocator> allocator;ComPtr<ID3D12GraphicsCommandList> list;
    ComPtr<ID3D12RootSignature> root;ComPtr<ID3D12PipelineState> pipeline;ComPtr<ID3D12Fence> renderFence;Handle renderEvent;UINT64 renderValue=0;
    UINT rtvStride=0,w=0,h=0;bool tearing=false;bool windowClosed=false;
    static LRESULT CALLBACK wndproc(HWND w,UINT msg,WPARAM wp,LPARAM lp){if(msg==WM_NCHITTEST)return HTTRANSPARENT;if(msg==WM_MOUSEACTIVATE)return MA_NOACTIVATE;if(msg==WM_CLOSE){DestroyWindow(w);return 0;}if(msg==WM_DESTROY){PostQuitMessage(0);return 0;}return DefWindowProcW(w,msg,wp,lp);}
    void waitRender(){hr(queue->Signal(renderFence.Get(),++renderValue),"Signal renderer");if(renderFence->GetCompletedValue()<renderValue){hr(renderFence->SetEventOnCompletion(renderValue,renderEvent.h),"Renderer fence event");if(WaitForSingleObject(renderEvent.h,2000)!=WAIT_OBJECT_0)throw std::runtime_error("Renderer fence timed out");}}
    void initShaders(const std::filesystem::path& shader){
        D3D12_ROOT_PARAMETER p[3]{};p[0].ParameterType=D3D12_ROOT_PARAMETER_TYPE_32BIT_CONSTANTS;p[0].Constants={0,0,16};p[0].ShaderVisibility=D3D12_SHADER_VISIBILITY_PIXEL;
        for(UINT i=0;i<2;i++){p[i+1].ParameterType=D3D12_ROOT_PARAMETER_TYPE_SRV;p[i+1].Descriptor={i,0};p[i+1].ShaderVisibility=D3D12_SHADER_VISIBILITY_PIXEL;}
        D3D12_ROOT_SIGNATURE_DESC rd{};rd.NumParameters=3;rd.pParameters=p;rd.Flags=D3D12_ROOT_SIGNATURE_FLAG_ALLOW_INPUT_ASSEMBLER_INPUT_LAYOUT;
        ComPtr<ID3DBlob> sig,err;hr(D3D12SerializeRootSignature(&rd,D3D_ROOT_SIGNATURE_VERSION_1,&sig,&err),"Serialize root signature");hr(dev->CreateRootSignature(0,sig->GetBufferPointer(),sig->GetBufferSize(),IID_PPV_ARGS(&root)),"Create root signature");
        auto compile=[&](const char* entry,const char* target){ComPtr<ID3DBlob> code,errors;auto r=D3DCompileFromFile(shader.c_str(),nullptr,nullptr,entry,target,D3DCOMPILE_OPTIMIZATION_LEVEL3,0,&code,&errors);if(FAILED(r)&&errors)throw std::runtime_error(std::string(static_cast<const char*>(errors->GetBufferPointer()),errors->GetBufferSize()));hr(r,"Compile prediction shader");return code;};
        auto vs=compile("VS","vs_5_1"),ps=compile("PS","ps_5_1");D3D12_GRAPHICS_PIPELINE_STATE_DESC d{};d.pRootSignature=root.Get();d.VS={vs->GetBufferPointer(),vs->GetBufferSize()};d.PS={ps->GetBufferPointer(),ps->GetBufferSize()};d.SampleMask=UINT_MAX;
        auto& b=d.BlendState.RenderTarget[0];b.SrcBlend=D3D12_BLEND_ONE;b.DestBlend=D3D12_BLEND_ZERO;b.BlendOp=D3D12_BLEND_OP_ADD;b.SrcBlendAlpha=D3D12_BLEND_ONE;b.DestBlendAlpha=D3D12_BLEND_ZERO;b.BlendOpAlpha=D3D12_BLEND_OP_ADD;b.LogicOp=D3D12_LOGIC_OP_NOOP;b.RenderTargetWriteMask=D3D12_COLOR_WRITE_ENABLE_ALL;
        d.RasterizerState.FillMode=D3D12_FILL_MODE_SOLID;d.RasterizerState.CullMode=D3D12_CULL_MODE_NONE;d.RasterizerState.DepthClipEnable=TRUE;
        d.DepthStencilState.DepthWriteMask=D3D12_DEPTH_WRITE_MASK_ZERO;d.DepthStencilState.DepthFunc=D3D12_COMPARISON_FUNC_ALWAYS;d.DepthStencilState.StencilReadMask=D3D12_DEFAULT_STENCIL_READ_MASK;d.DepthStencilState.StencilWriteMask=D3D12_DEFAULT_STENCIL_WRITE_MASK;
        D3D12_DEPTH_STENCILOP_DESC st{D3D12_STENCIL_OP_KEEP,D3D12_STENCIL_OP_KEEP,D3D12_STENCIL_OP_KEEP,D3D12_COMPARISON_FUNC_ALWAYS};d.DepthStencilState.FrontFace=d.DepthStencilState.BackFace=st;
        d.PrimitiveTopologyType=D3D12_PRIMITIVE_TOPOLOGY_TYPE_TRIANGLE;d.NumRenderTargets=1;d.RTVFormats[0]=DXGI_FORMAT_B8G8R8A8_UNORM;d.SampleDesc.Count=1;
        hr(dev->CreateGraphicsPipelineState(&d,IID_PPV_ARGS(&pipeline)),"Create prediction pipeline");
    }
public:
    HWND hwnd=nullptr;ComPtr<ID3D12Resource> buffers[3];Handle share[3],readyHandle;ComPtr<ID3D12Fence> captureFence;UINT64 allocSize[3]{},bytes=0;
    ~Presenter(){if(hwnd&&IsWindow(hwnd))DestroyWindow(hwnd);}
    void init(LUID adapter,UINT width,UINT height,UINT64 capacity,const std::filesystem::path& shader){w=width;h=height;bytes=(capacity+3)&~UINT64(3);
        hr(CreateDXGIFactory2(0,IID_PPV_ARGS(&factory)),"Create DXGI factory");ComPtr<IDXGIAdapter1> a;hr(factory->EnumAdapterByLuid(adapter,IID_PPV_ARGS(&a)),"Match CUDA/D3D12 adapter");hr(D3D12CreateDevice(a.Get(),D3D_FEATURE_LEVEL_11_0,IID_PPV_ARGS(&dev)),"Create D3D12 device");
        D3D12_COMMAND_QUEUE_DESC q{};q.Type=D3D12_COMMAND_LIST_TYPE_DIRECT;hr(dev->CreateCommandQueue(&q,IID_PPV_ARGS(&queue)),"Create graphics queue");
        D3D12_HEAP_PROPERTIES hp{};hp.Type=D3D12_HEAP_TYPE_DEFAULT;hp.CreationNodeMask=hp.VisibleNodeMask=1;D3D12_RESOURCE_DESC res{};res.Dimension=D3D12_RESOURCE_DIMENSION_BUFFER;res.Width=bytes;res.Height=1;res.DepthOrArraySize=1;res.MipLevels=1;res.SampleDesc.Count=1;res.Layout=D3D12_TEXTURE_LAYOUT_ROW_MAJOR;
        auto info=dev->GetResourceAllocationInfo(0,1,&res);
        for(UINT i=0;i<3;i++){allocSize[i]=info.SizeInBytes;hr(dev->CreateCommittedResource(&hp,D3D12_HEAP_FLAG_SHARED,&res,D3D12_RESOURCE_STATE_COMMON,nullptr,IID_PPV_ARGS(&buffers[i])),"Allocate shared GPU buffer");hr(dev->CreateSharedHandle(buffers[i].Get(),nullptr,GENERIC_ALL,nullptr,&share[i].h),"Share GPU buffer");}
        hr(dev->CreateFence(0,D3D12_FENCE_FLAG_SHARED,IID_PPV_ARGS(&captureFence)),"Create capture fence");hr(dev->CreateSharedHandle(captureFence.Get(),nullptr,GENERIC_ALL,nullptr,&readyHandle.h),"Share capture fence");
        hr(dev->CreateFence(0,D3D12_FENCE_FLAG_NONE,IID_PPV_ARGS(&renderFence)),"Create render fence");renderEvent.h=CreateEventW(nullptr,FALSE,FALSE,nullptr);if(!renderEvent.h)throw std::runtime_error("Create render event failed");
        WNDCLASSW wc{};wc.lpfnWndProc=wndproc;wc.hInstance=GetModuleHandleW(nullptr);wc.lpszClassName=L"FGInputDrivenV1Output";RegisterClassW(&wc);
        hwnd=CreateWindowExW(WS_EX_NOACTIVATE|WS_EX_TOOLWINDOW|WS_EX_TOPMOST|WS_EX_TRANSPARENT,wc.lpszClassName,L"FG InputDriven V1",WS_POPUP|WS_DISABLED,0,0,w,h,nullptr,nullptr,wc.hInstance,nullptr);if(!hwnd)throw std::runtime_error("Create output window failed");
        ComPtr<IDXGIFactory5> f5;if(SUCCEEDED(factory.As(&f5))){BOOL t=FALSE;if(SUCCEEDED(f5->CheckFeatureSupport(DXGI_FEATURE_PRESENT_ALLOW_TEARING,&t,sizeof t)))tearing=t!=FALSE;}
        DXGI_SWAP_CHAIN_DESC1 sc{};sc.Width=w;sc.Height=h;sc.Format=DXGI_FORMAT_B8G8R8A8_UNORM;sc.SampleDesc.Count=1;sc.BufferUsage=DXGI_USAGE_RENDER_TARGET_OUTPUT;sc.BufferCount=2;sc.Scaling=DXGI_SCALING_STRETCH;sc.SwapEffect=DXGI_SWAP_EFFECT_FLIP_DISCARD;sc.AlphaMode=DXGI_ALPHA_MODE_IGNORE;sc.Flags=tearing?DXGI_SWAP_CHAIN_FLAG_ALLOW_TEARING:0;
        ComPtr<IDXGISwapChain1> s;hr(factory->CreateSwapChainForHwnd(queue.Get(),hwnd,&sc,nullptr,nullptr,&s),"Create flip-model swap chain");hr(s.As(&swap),"Query swap chain");factory->MakeWindowAssociation(hwnd,DXGI_MWA_NO_ALT_ENTER);
        D3D12_DESCRIPTOR_HEAP_DESC hd{};hd.Type=D3D12_DESCRIPTOR_HEAP_TYPE_RTV;hd.NumDescriptors=2;hr(dev->CreateDescriptorHeap(&hd,IID_PPV_ARGS(&rtvHeap)),"RTV heap");rtvStride=dev->GetDescriptorHandleIncrementSize(hd.Type);auto r=rtvHeap->GetCPUDescriptorHandleForHeapStart();for(UINT i=0;i<2;i++){hr(swap->GetBuffer(i,IID_PPV_ARGS(&back[i])),"Swap buffer");dev->CreateRenderTargetView(back[i].Get(),nullptr,r);r.ptr+=rtvStride;}
        hr(dev->CreateCommandAllocator(D3D12_COMMAND_LIST_TYPE_DIRECT,IID_PPV_ARGS(&allocator)),"Create allocator");hr(dev->CreateCommandList(0,D3D12_COMMAND_LIST_TYPE_DIRECT,allocator.Get(),nullptr,IID_PPV_ARGS(&list)),"Create command list");hr(list->Close(),"Close initial list");initShaders(shader);
    }
    bool messages(){MSG m;while(PeekMessageW(&m,nullptr,0,0,PM_REMOVE)){if(m.message==WM_QUIT)windowClosed=true;TranslateMessage(&m);DispatchMessageW(&m);}return !windowClosed;}
    void show(HWND target,bool visible){if(!visible){if(IsWindowVisible(hwnd))ShowWindow(hwnd,SW_HIDE);return;}RECT r{};POINT p{};if(!GetClientRect(target,&r)||!ClientToScreen(target,&p))return;if(r.right<=0||r.bottom<=0)return;RECT old{};GetWindowRect(hwnd,&old);if(!IsWindowVisible(hwnd)||old.left!=p.x||old.top!=p.y||old.right-old.left!=r.right||old.bottom-old.top!=r.bottom)SetWindowPos(hwnd,HWND_TOPMOST,p.x,p.y,r.right,r.bottom,SWP_NOACTIVATE|SWP_SHOWWINDOW);}
    bool draw(unsigned slot,UINT64 captured,const Params& p){
        hr(queue->Wait(captureFence.Get(),captured),"Wait for CUDA capture");hr(allocator->Reset(),"Reset allocator");hr(list->Reset(allocator.Get(),pipeline.Get()),"Reset list");UINT i=swap->GetCurrentBackBufferIndex();D3D12_RESOURCE_BARRIER bar{};bar.Type=D3D12_RESOURCE_BARRIER_TYPE_TRANSITION;bar.Transition={back[i].Get(),D3D12_RESOURCE_BARRIER_ALL_SUBRESOURCES,D3D12_RESOURCE_STATE_PRESENT,D3D12_RESOURCE_STATE_RENDER_TARGET};list->ResourceBarrier(1,&bar);
        auto r=rtvHeap->GetCPUDescriptorHandleForHeapStart();r.ptr+=SIZE_T(i)*rtvStride;list->OMSetRenderTargets(1,&r,FALSE,nullptr);D3D12_VIEWPORT vp{0,0,float(w),float(h),0,1};D3D12_RECT rect{0,0,LONG(w),LONG(h)};list->RSSetViewports(1,&vp);list->RSSetScissorRects(1,&rect);
        list->SetGraphicsRootSignature(root.Get());list->SetGraphicsRoot32BitConstants(0,16,&p,0);list->SetGraphicsRootShaderResourceView(1,buffers[slot]->GetGPUVirtualAddress());list->SetGraphicsRootShaderResourceView(2,buffers[2]->GetGPUVirtualAddress());list->IASetPrimitiveTopology(D3D_PRIMITIVE_TOPOLOGY_TRIANGLELIST);list->DrawInstanced(3,1,0,0);
        std::swap(bar.Transition.StateBefore,bar.Transition.StateAfter);list->ResourceBarrier(1,&bar);hr(list->Close(),"Close prediction list");ID3D12CommandList* ls[]={list.Get()};queue->ExecuteCommandLists(1,ls);
        auto result=swap->Present(0,DXGI_PRESENT_DO_NOT_WAIT|(tearing?DXGI_PRESENT_ALLOW_TEARING:0));waitRender();if(result==DXGI_ERROR_WAS_STILL_DRAWING||result==DXGI_STATUS_OCCLUDED)return false;hr(result,"Present");return true;
    }
};
}
