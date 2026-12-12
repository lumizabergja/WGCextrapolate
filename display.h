#pragma once
using Microsoft::WRL::ComPtr;
void hr(HRESULT r){
    if(FAILED(r)) throw std::runtime_error("Direct3D error "+std::to_string(r));
}

struct Buffer {
    ComPtr<ID3D11Buffer> raw;
    ComPtr<ID3D11ShaderResourceView> view;
    CUgraphicsResource resource{};
    CUdeviceptr ptr{};
    UINT size{};
    bool mapped{};
    void init(ID3D11Device* device,UINT bytes){
        size=(bytes+3)&~3u;
        D3D11_BUFFER_DESC desc{};
        desc.ByteWidth=size;
        desc.BindFlags=D3D11_BIND_SHADER_RESOURCE;
        hr(device->CreateBuffer(&desc,nullptr,&raw));
        D3D11_SHADER_RESOURCE_VIEW_DESC srv{};
        srv.Format=DXGI_FORMAT_R32_UINT;
        srv.ViewDimension=D3D11_SRV_DIMENSION_BUFFER;
        srv.Buffer.NumElements=size/4;
        hr(device->CreateShaderResourceView(raw.Get(),&srv,&view));
        check(cuGraphicsD3D11RegisterResource(&resource,raw.Get(),CU_GRAPHICS_REGISTER_FLAGS_NONE));
    }
    CUdeviceptr map(CUstream stream){
        if(!mapped){
            check(cuGraphicsMapResources(1,&resource,stream));
            mapped=true;
            size_t bytes{};
            check(cuGraphicsResourceGetMappedPointer(&ptr,&bytes,resource));
            if(bytes<size) throw std::runtime_error("Short CUDA mapping");
        }
        return ptr;
    }
    void release(CUstream stream){
        check(cuGraphicsUnmapResources(1,&resource,stream));
        mapped=false;
    }
    ~Buffer(){
        if(mapped) cuGraphicsUnmapResources(1,&resource,0);
        if(resource) cuGraphicsUnregisterResource(resource);
    }
};

constexpr char shader[]=R"(
Buffer<uint> pixels:register(t0);
cbuffer Image {uint stride;uint width;uint height;uint pad;}
float4 vs(uint i:SV_VertexID):SV_Position {
    return float4(i==1?3:-1,i==2?-3:1,0,1);
}
float4 ps(float4 p:SV_Position):SV_Target {
    uint n=pixels[uint(p.y)*stride+uint(p.x)];
    return float4((n>>16)&255,(n>>8)&255,n&255,255)/255.0;
}
)";
ComPtr<ID3DBlob> compile(const char* name,const char* model){
    ComPtr<ID3DBlob> blob,errors;
    auto r=D3DCompile(shader,sizeof(shader)-1,nullptr,nullptr,nullptr,name,model,
                      D3DCOMPILE_OPTIMIZATION_LEVEL3,0,&blob,&errors);
    if(FAILED(r)&&errors) throw std::runtime_error((char*)errors->GetBufferPointer());
    hr(r);
    return blob;
}
struct Display {
    ComPtr<ID3D11Device> dev;
    ComPtr<ID3D11DeviceContext> dc;
    Reflex reflex;
    ComPtr<IDXGIFactory2> factory;
    ComPtr<IDXGISwapChain2> swap;
    ComPtr<ID3D11RenderTargetView> target;
    ComPtr<ID3D11VertexShader> vs;
    ComPtr<ID3D11PixelShader> ps;
    ComPtr<ID3D11Buffer> constants[2];
    Buffer raw[3],synthetic[2];
    HANDLE available{};
    UINT flags{};
    void init(Capture& cap){
        hr(CreateDXGIFactory1(IID_PPV_ARGS(&factory)));
        CUdevice gpu;
        check(cuCtxGetDevice(&gpu));
        ComPtr<IDXGIAdapter1> adapter;
        for(UINT i=0;;++i){
            adapter.Reset();
            hr(factory->EnumAdapters1(i,&adapter));
            CUdevice candidate;
            if(cuD3D11GetDevice(&candidate,adapter.Get())==CUDA_SUCCESS&&candidate==gpu) break;
        }
        hr(D3D11CreateDevice(adapter.Get(),D3D_DRIVER_TYPE_UNKNOWN,nullptr,0,nullptr,0,
                             D3D11_SDK_VERSION,&dev,nullptr,&dc));
        for(int i=0;i<3;++i){
            raw[i].init(dev.Get(),cap.capacity);
            cap.color[i]=raw[i].map(0);
        }
        check(cuStreamSynchronize(0));
        cap.grab(0);
    }
    void attach(HWND window,const Capture& cap){
        UINT w=cap.width,h=cap.height;
        DXGI_SWAP_CHAIN_DESC1 desc{};
        desc.Width=w; desc.Height=h;
        desc.Format=DXGI_FORMAT_B8G8R8A8_UNORM;
        desc.SampleDesc.Count=1;
        desc.BufferUsage=DXGI_USAGE_RENDER_TARGET_OUTPUT;
        desc.BufferCount=2;
        desc.SwapEffect=DXGI_SWAP_EFFECT_FLIP_DISCARD;
        desc.Flags=DXGI_SWAP_CHAIN_FLAG_FRAME_LATENCY_WAITABLE_OBJECT;
        ComPtr<IDXGIFactory5> f5;
        BOOL tearing=FALSE;
        if(SUCCEEDED(factory.As(&f5))&&SUCCEEDED(f5->CheckFeatureSupport(
              DXGI_FEATURE_PRESENT_ALLOW_TEARING,&tearing,sizeof tearing))&&tearing){
            desc.Flags|=DXGI_SWAP_CHAIN_FLAG_ALLOW_TEARING;
            flags=DXGI_PRESENT_ALLOW_TEARING;
        }
        ComPtr<IDXGISwapChain1> chain;
        hr(factory->CreateSwapChainForHwnd(dev.Get(),window,&desc,nullptr,nullptr,&chain));
        hr(chain.As(&swap));
        hr(swap->SetMaximumFrameLatency(1));
        available=swap->GetFrameLatencyWaitableObject();
        if(!available) throw std::runtime_error("Missing presentation handle");
        ComPtr<ID3D11Texture2D> back;
        hr(swap->GetBuffer(0,IID_PPV_ARGS(&back)));
        hr(dev->CreateRenderTargetView(back.Get(),nullptr,&target));
        auto vertex=compile("vs","vs_5_0"),pixel=compile("ps","ps_5_0");
        hr(dev->CreateVertexShader(vertex->GetBufferPointer(),vertex->GetBufferSize(),nullptr,&vs));
        hr(dev->CreatePixelShader(pixel->GetBufferPointer(),pixel->GetBufferSize(),nullptr,&ps));
        for(int i=0;i<2;++i){
            synthetic[i].init(dev.Get(),w*h*4);
            check(cuGraphicsResourceSetMapFlags(synthetic[i].resource,CU_GRAPHICS_MAP_RESOURCE_FLAGS_WRITE_DISCARD));
            UINT image[]={i?w:cap.stride,w,h,0};
            D3D11_SUBRESOURCE_DATA data{image};
            D3D11_BUFFER_DESC cb{};
            cb.ByteWidth=16;
            cb.Usage=D3D11_USAGE_IMMUTABLE;
            cb.BindFlags=D3D11_BIND_CONSTANT_BUFFER;
            hr(dev->CreateBuffer(&cb,&data,&constants[i]));
        }
        D3D11_VIEWPORT viewport{0,0,float(w),float(h),0,1};
        dc->RSSetViewports(1,&viewport);
        dc->VSSetShader(vs.Get(),nullptr,0);
        dc->PSSetShader(ps.Get(),nullptr,0);
        dc->IASetPrimitiveTopology(D3D11_PRIMITIVE_TOPOLOGY_TRIANGLELIST);
        reflex.start(dev.Get());
    }
    void present(Buffer& b,bool generated,double* submit=nullptr){
        reflex.mark(SIMULATION_END);
        reflex.mark(RENDERSUBMIT_START);
        dc->OMSetRenderTargets(1,target.GetAddressOf(),nullptr);
        dc->PSSetConstantBuffers(0,1,constants[generated].GetAddressOf());
        dc->PSSetShaderResources(0,1,b.view.GetAddressOf());
        dc->Draw(3,0);
        ID3D11ShaderResourceView* empty=nullptr;
        dc->PSSetShaderResources(0,1,&empty);
        reflex.mark(RENDERSUBMIT_END);
        reflex.mark(PRESENT_START);
        if(submit)*submit=clockSec();
        auto result=swap->Present(0,flags);
        reflex.mark(PRESENT_END);
        hr(result);
        reflex.afterPresent();
    }
    ~Display(){
        if(dc) dc->ClearState();
        if(available) CloseHandle(available);
    }
};
