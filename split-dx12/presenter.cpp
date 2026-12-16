#include "shared.h"
#include <d3dcompiler.h>
#include <mmsystem.h>
#include <algorithm>
static bool quit=false;
static LRESULT CALLBACK windowProc(HWND w,UINT msg,WPARAM wp,LPARAM lp){
    if(msg==WM_NCHITTEST)return HTTRANSPARENT;
    if(msg==WM_MOUSEACTIVATE)return MA_NOACTIVATE;
    if(msg==WM_HOTKEY||msg==WM_DESTROY||msg==WM_CLOSE){quit=true;return 0;}
    return DefWindowProcW(w,msg,wp,lp);
}
static void pump(){MSG m;while(PeekMessageW(&m,nullptr,0,0,PM_REMOVE)){if(m.message==WM_QUIT)quit=true;TranslateMessage(&m);DispatchMessageW(&m);}}
template<class T>static ComPtr<T> importObject(ID3D12Device* dev,const std::wstring& n){
    Handle h;hr(dev->OpenSharedHandleByName(n.c_str(),GENERIC_ALL,&h.h));
    ComPtr<T> o;hr(dev->OpenSharedHandle(h.h,IID_PPV_ARGS(&o)));return o;
}
static ComPtr<ID3DBlob> compile(const char* src,const char* entry,const char* target){
    ComPtr<ID3DBlob> code,err;HRESULT r=D3DCompile(src,strlen(src),nullptr,nullptr,nullptr,entry,target,D3DCOMPILE_OPTIMIZATION_LEVEL3,0,&code,&err);
    if(FAILED(r)&&err)throw std::runtime_error(static_cast<const char*>(err->GetBufferPointer()));hr(r);return code;
}
static const char* shader=R"(
ByteAddressBuffer frame : register(t0);
cbuffer Params : register(b0) { uint width; uint height; uint pitch; uint pad; };
struct V { float4 p:SV_Position; float2 uv:TEXCOORD0; };
V vs(uint i:SV_VertexID) {
    V o; float2 t=float2((i<<1)&2,i&2);o.uv=t;o.p=float4(t*float2(2,-2)+float2(-1,1),0,1);return o;
}
float4 ps(V i):SV_Target {
    uint2 xy=min(uint2(saturate(i.uv)*float2(width,height)),uint2(width-1,height-1));
    uint p=frame.Load((xy.y*pitch+xy.x)*4);
    return float4((p>>16)&255,(p>>8)&255,p&255,255)/255.0;
}
)";
struct Input{ComPtr<ID3D12Resource> buffer;ComPtr<ID3D12Fence> fence;};
struct Presenter{
    HWND w{};UINT outW{},outH{},presentFlags{};
    ComPtr<IDXGIFactory4> factory;ComPtr<ID3D12Device> dev;ComPtr<ID3D12CommandQueue> queue;
    ComPtr<IDXGISwapChain3> swap;ComPtr<ID3D12DescriptorHeap> rtv;
    ComPtr<ID3D12Resource> back[2];ComPtr<ID3D12CommandAllocator> alloc;ComPtr<ID3D12GraphicsCommandList> list;
    ComPtr<ID3D12RootSignature> root;ComPtr<ID3D12PipelineState> pipeline;
    ComPtr<ID3D12Fence> localFence;Handle latency,event;UINT64 localPoint{};UINT rtvStep{};
    Input in[slots];
    void init(HWND window,const Session& s,LONG64 gen){
        w=window;dev=makeDevice(s.adapter,factory);
        for(int i=0;i<slots;i++){in[i].buffer=importObject<ID3D12Resource>(dev.Get(),name(gen,L"buffer",i));in[i].fence=importObject<ID3D12Fence>(dev.Get(),name(gen,L"fence",i));}
        D3D12_COMMAND_QUEUE_DESC q{};q.Type=D3D12_COMMAND_LIST_TYPE_DIRECT;hr(dev->CreateCommandQueue(&q,IID_PPV_ARGS(&queue)));
        hr(dev->CreateCommandAllocator(D3D12_COMMAND_LIST_TYPE_DIRECT,IID_PPV_ARGS(&alloc)));
        hr(dev->CreateFence(0,D3D12_FENCE_FLAG_NONE,IID_PPV_ARGS(&localFence)));
        event.h=CreateEventW(nullptr,FALSE,FALSE,nullptr);require(event.h!=nullptr,"GPU completion event failed");
        HWND game=reinterpret_cast<HWND>(s.hwnd);MONITORINFO mi{sizeof mi};
        require(GetMonitorInfoW(MonitorFromWindow(game,MONITOR_DEFAULTTONEAREST),&mi)!=FALSE,"Game monitor unavailable");
        auto r=mi.rcMonitor;outW=r.right-r.left;outH=r.bottom-r.top;
        SetWindowPos(w,HWND_TOPMOST,r.left,r.top,outW,outH,SWP_NOACTIVATE);
        DXGI_SWAP_CHAIN_DESC1 d{};d.Width=outW;d.Height=outH;d.Format=DXGI_FORMAT_B8G8R8A8_UNORM;
        d.SampleDesc.Count=1;d.BufferUsage=DXGI_USAGE_RENDER_TARGET_OUTPUT;d.BufferCount=2;
        d.SwapEffect=DXGI_SWAP_EFFECT_FLIP_DISCARD;d.Scaling=DXGI_SCALING_STRETCH;d.AlphaMode=DXGI_ALPHA_MODE_IGNORE;
        d.Flags=DXGI_SWAP_CHAIN_FLAG_FRAME_LATENCY_WAITABLE_OBJECT;
        ComPtr<IDXGIFactory5> f5;BOOL tearing=FALSE;
        if(SUCCEEDED(factory.As(&f5))&&SUCCEEDED(f5->CheckFeatureSupport(DXGI_FEATURE_PRESENT_ALLOW_TEARING,&tearing,sizeof tearing))&&tearing){
            d.Flags|=DXGI_SWAP_CHAIN_FLAG_ALLOW_TEARING;presentFlags=DXGI_PRESENT_ALLOW_TEARING;
        }
        ComPtr<IDXGISwapChain1> sc;hr(factory->CreateSwapChainForHwnd(queue.Get(),w,&d,nullptr,nullptr,&sc));
        hr(factory->MakeWindowAssociation(w,DXGI_MWA_NO_ALT_ENTER));hr(sc.As(&swap));hr(swap->SetMaximumFrameLatency(1));
        latency.h=swap->GetFrameLatencyWaitableObject();require(latency.h!=nullptr,"DXGI latency waitable object unavailable");
        D3D12_DESCRIPTOR_HEAP_DESC hd{};hd.Type=D3D12_DESCRIPTOR_HEAP_TYPE_RTV;hd.NumDescriptors=2;hr(dev->CreateDescriptorHeap(&hd,IID_PPV_ARGS(&rtv)));
        rtvStep=dev->GetDescriptorHandleIncrementSize(D3D12_DESCRIPTOR_HEAP_TYPE_RTV);
        auto handle=rtv->GetCPUDescriptorHandleForHeapStart();
        for(UINT i=0;i<2;i++){hr(swap->GetBuffer(i,IID_PPV_ARGS(&back[i])));dev->CreateRenderTargetView(back[i].Get(),nullptr,handle);handle.ptr+=rtvStep;}
        D3D12_ROOT_PARAMETER p[2]{};p[0].ParameterType=D3D12_ROOT_PARAMETER_TYPE_SRV;p[0].Descriptor.ShaderRegister=0;p[0].ShaderVisibility=D3D12_SHADER_VISIBILITY_PIXEL;
        p[1].ParameterType=D3D12_ROOT_PARAMETER_TYPE_32BIT_CONSTANTS;p[1].Constants.ShaderRegister=0;p[1].Constants.Num32BitValues=4;p[1].ShaderVisibility=D3D12_SHADER_VISIBILITY_PIXEL;
        D3D12_ROOT_SIGNATURE_DESC rs{};rs.NumParameters=2;rs.pParameters=p;
        ComPtr<ID3DBlob> signature,errors;hr(D3D12SerializeRootSignature(&rs,D3D_ROOT_SIGNATURE_VERSION_1,&signature,&errors));
        hr(dev->CreateRootSignature(0,signature->GetBufferPointer(),signature->GetBufferSize(),IID_PPV_ARGS(&root)));
        auto vs=compile(shader,"vs","vs_5_1"),ps=compile(shader,"ps","ps_5_1");
        D3D12_GRAPHICS_PIPELINE_STATE_DESC state{};state.pRootSignature=root.Get();
        state.VS={vs->GetBufferPointer(),vs->GetBufferSize()};state.PS={ps->GetBufferPointer(),ps->GetBufferSize()};
        auto& blend=state.BlendState.RenderTarget[0];blend.SrcBlend=D3D12_BLEND_ONE;blend.DestBlend=D3D12_BLEND_ZERO;blend.BlendOp=D3D12_BLEND_OP_ADD;blend.SrcBlendAlpha=D3D12_BLEND_ONE;blend.DestBlendAlpha=D3D12_BLEND_ZERO;blend.BlendOpAlpha=D3D12_BLEND_OP_ADD;blend.LogicOp=D3D12_LOGIC_OP_NOOP;blend.RenderTargetWriteMask=D3D12_COLOR_WRITE_ENABLE_ALL;
        state.SampleMask=UINT_MAX;state.RasterizerState.FillMode=D3D12_FILL_MODE_SOLID;state.RasterizerState.CullMode=D3D12_CULL_MODE_NONE;state.RasterizerState.DepthClipEnable=TRUE;
        state.DepthStencilState.DepthWriteMask=D3D12_DEPTH_WRITE_MASK_ZERO;state.DepthStencilState.DepthFunc=D3D12_COMPARISON_FUNC_ALWAYS;
        auto stencil=D3D12_DEPTH_STENCILOP_DESC{D3D12_STENCIL_OP_KEEP,D3D12_STENCIL_OP_KEEP,D3D12_STENCIL_OP_KEEP,D3D12_COMPARISON_FUNC_ALWAYS};
        state.DepthStencilState.FrontFace=state.DepthStencilState.BackFace=stencil;
        state.PrimitiveTopologyType=D3D12_PRIMITIVE_TOPOLOGY_TYPE_TRIANGLE;state.NumRenderTargets=1;state.RTVFormats[0]=d.Format;state.SampleDesc.Count=1;
        hr(dev->CreateGraphicsPipelineState(&state,IID_PPV_ARGS(&pipeline)));
        hr(dev->CreateCommandList(0,D3D12_COMMAND_LIST_TYPE_DIRECT,alloc.Get(),pipeline.Get(),IID_PPV_ARGS(&list)));hr(list->Close());
    }
    void sync(){
        if(!localPoint)return;
        auto completed=localFence->GetCompletedValue();require(completed!=UINT64_MAX,"GPU removed");
        if(completed<localPoint){
            hr(localFence->SetEventOnCompletion(localPoint,event.h));
            require(WaitForSingleObject(event.h,3000)==WAIT_OBJECT_0,"DX12 GPU timeout");
        }
    }
    bool draw(Session& s,int i,UINT64 point){
        auto& input=in[i];
        auto ready=WaitForSingleObject(latency.h,20);
        if(ready==WAIT_TIMEOUT)return false;
        require(ready==WAIT_OBJECT_0,"Swap chain wait failed");
        sync();hr(alloc->Reset());hr(list->Reset(alloc.Get(),pipeline.Get()));
        UINT bi=swap->GetCurrentBackBufferIndex();auto handle=rtv->GetCPUDescriptorHandleForHeapStart();handle.ptr+=SIZE_T(bi)*rtvStep;
        barrier(list.Get(),back[bi].Get(),D3D12_RESOURCE_STATE_PRESENT,D3D12_RESOURCE_STATE_RENDER_TARGET);
        barrier(list.Get(),input.buffer.Get(),D3D12_RESOURCE_STATE_COMMON,D3D12_RESOURCE_STATE_PIXEL_SHADER_RESOURCE);
        D3D12_VIEWPORT vp{0,0,float(outW),float(outH),0,1};D3D12_RECT rect{0,0,LONG(outW),LONG(outH)};
        list->RSSetViewports(1,&vp);list->RSSetScissorRects(1,&rect);list->OMSetRenderTargets(1,&handle,FALSE,nullptr);
        list->SetGraphicsRootSignature(root.Get());list->SetGraphicsRootShaderResourceView(0,input.buffer->GetGPUVirtualAddress());
        UINT constants[]={s.width,s.height,s.stride,0};list->SetGraphicsRoot32BitConstants(1,4,constants,0);
        list->IASetPrimitiveTopology(D3D_PRIMITIVE_TOPOLOGY_TRIANGLELIST);list->DrawInstanced(3,1,0,0);
        barrier(list.Get(),input.buffer.Get(),D3D12_RESOURCE_STATE_PIXEL_SHADER_RESOURCE,D3D12_RESOURCE_STATE_COMMON);
        barrier(list.Get(),back[bi].Get(),D3D12_RESOURCE_STATE_RENDER_TARGET,D3D12_RESOURCE_STATE_PRESENT);
        hr(list->Close());hr(queue->Wait(input.fence.Get(),point));ID3D12CommandList* lists[]={list.Get()};
        queue->ExecuteCommandLists(1,lists);
        hr(queue->Signal(input.fence.Get(),point+1));hr(queue->Signal(localFence.Get(),++localPoint));
        HRESULT result=swap->Present(0,presentFlags);hr(result);
        sync();return true;
    }
    ~Presenter(){if(queue&&localFence&&event.h){try{sync();}catch(...){}}}
};
static void play(HWND window,Directory& dir,LONG64 gen){
    Mapping<Session> mapping;mapping.open(name(gen,L"session"),false);auto& s=*mapping.p;
    require(s.version==1&&s.width&&s.height&&s.stride>=s.width&&UINT64(s.stride)*s.height*4<=s.capacity,"Invalid capture metadata");
    Handle owner;owner.h=OpenProcess(SYNCHRONIZE,FALSE,s.owner);if(!ownerAlive(owner.h))return;
    Handle wake;wake.h=OpenEventW(SYNCHRONIZE,FALSE,name(gen,L"wake").c_str());require(wake.h!=nullptr,"Frame event missing");
    Presenter p;p.init(window,s,gen);LONG64 last=0;
    HWND game=reinterpret_cast<HWND>(s.hwnd);
    while(!quit&&load64(&dir.generation)==gen&&ownerAlive(owner.h)&&IsWindow(game)){
        pump();DWORD fg{};GetWindowThreadProcessId(GetForegroundWindow(),&fg);
        if(fg!=s.pid||IsIconic(game)){ShowWindow(window,SW_HIDE);WaitForSingleObject(wake.h,10);continue;}
        int best=-1;LONG64 sequence=last;
        for(int i=0;i<slots;i++){
            auto& slot=s.slot[i];if(load(&slot.state)!=READY)continue;
            auto seq=load64(&slot.seq);auto point=UINT64(load64(&slot.point));auto done=p.in[i].fence->GetCompletedValue();
            require(done!=UINT64_MAX,"GPU removed");if(seq>sequence&&done>=point){best=i;sequence=seq;}
        }
        if(best<0){WaitForSingleObject(wake.h,2);continue;}
        auto& slot=s.slot[best];if(!cas(&slot.state,READY,READING))continue;
        auto point=UINT64(load64(&slot.point));sequence=load64(&slot.seq);
        // Recheck after claiming: producer could have replaced the old READY slot.
        if(sequence<=last||p.in[best].fence->GetCompletedValue()<point){InterlockedExchange(&slot.state,READY);continue;}
        bool rendered=p.draw(s,best,point);
        if(rendered){last=sequence;InterlockedExchange(&slot.state,FREE);ShowWindow(window,SW_SHOWNOACTIVATE);}
        else InterlockedExchange(&slot.state,READY);
    }
    ShowWindow(window,SW_HIDE);
}
int WINAPI wWinMain(HINSTANCE h,HINSTANCE,LPWSTR,int){
    SetProcessDPIAware();timeBeginPeriod(1);
    Handle singleton;singleton.h=CreateMutexW(nullptr,TRUE,L"Local\\FG.SplitDX12.PresenterMutex.v1");
    if(!singleton.h||GetLastError()==ERROR_ALREADY_EXISTS){timeEndPeriod(1);return 1;}
    WNDCLASSW wc{};wc.hInstance=h;wc.lpszClassName=L"FGSplitPresenter";wc.lpfnWndProc=windowProc;wc.hCursor=LoadCursorW(nullptr,IDC_ARROW);
    RegisterClassW(&wc);
    HWND w=CreateWindowExW(WS_EX_TOPMOST|WS_EX_NOACTIVATE|WS_EX_TOOLWINDOW|WS_EX_TRANSPARENT,wc.lpszClassName,L"FG DX12 Presenter",WS_POPUP,0,0,1,1,nullptr,nullptr,h,nullptr);
    if(!w){timeEndPeriod(1);return 1;}
    SetWindowDisplayAffinity(w,0x11); // Best effort: never bypass a capture protection failure.
    if(!RegisterHotKey(w,1,MOD_CONTROL|MOD_ALT|MOD_NOREPEAT,VK_F12)){
        MessageBoxW(nullptr,L"Could not register Ctrl+Alt+F12 to exit Presenter.",L"FG Presenter",MB_ICONERROR);
        DestroyWindow(w);timeEndPeriod(1);return 1;
    }
    LONG64 failed=0;
    while(!quit){
        pump();
        try{
            Mapping<Directory> dir;dir.open(directoryName,false);
            LONG64 gen=load64(&dir.p->generation);
            if(gen&&gen!=failed){
                try{play(w,*dir.p,gen);}catch(const std::exception& e){ShowWindow(w,SW_HIDE);failed=gen;MessageBoxA(nullptr,e.what(),"FG DX12 Presenter",MB_ICONERROR);}
            }
        }catch(const std::exception&){}
        Sleep(20);
    }
    UnregisterHotKey(w,1);DestroyWindow(w);timeEndPeriod(1);return 0;
}
