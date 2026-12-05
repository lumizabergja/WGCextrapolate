#include <d3d11.h>
#include <d3dcompiler.h>
#include <wrl/client.h>
#include <algorithm>
#include <cmath>
#include <cstdio>
#include <cstdint>
#include <stdexcept>
#include <vector>
using Microsoft::WRL::ComPtr;

void check(HRESULT result) { if (FAILED(result)) throw std::runtime_error("D3D11 test operation failed"); }
int main() {
    constexpr int w=117, h=93, cols=(w+7)/8, rows=(h+7)/8;
    ComPtr<ID3D11Device> dev;
    ComPtr<ID3D11DeviceContext> ctx;
    check(D3D11CreateDevice(nullptr,D3D_DRIVER_TYPE_WARP,nullptr,0,nullptr,0,D3D11_SDK_VERSION,&dev,nullptr,&ctx));
    ComPtr<ID3DBlob> code,errors;
    auto hr=D3DCompileFromFile(L"Motion8.hlsl",nullptr,nullptr,"Estimate","cs_5_0",D3DCOMPILE_OPTIMIZATION_LEVEL3,0,&code,&errors);
    if(errors)std::fprintf(stderr,"%s",(char*)errors->GetBufferPointer());
    check(hr);
    ComPtr<ID3D11ComputeShader> cs;
    check(dev->CreateComputeShader(code->GetBufferPointer(),code->GetBufferSize(),nullptr,&cs));
    ctx->CSSetShader(cs.Get(),nullptr,0);
    const UINT extent[4]={w,h,0,0};
    D3D11_BUFFER_DESC cb{};cb.ByteWidth=16;cb.BindFlags=D3D11_BIND_CONSTANT_BUFFER;
    D3D11_SUBRESOURCE_DATA initial{extent,0,0};
    ComPtr<ID3D11Buffer> constants;check(dev->CreateBuffer(&cb,&initial,&constants));
    ctx->CSSetConstantBuffers(0,1,constants.GetAddressOf());
    D3D11_TEXTURE2D_DESC t{};t.Width=cols;t.Height=rows;t.MipLevels=t.ArraySize=t.SampleDesc.Count=1;
    t.Format=DXGI_FORMAT_R32G32_FLOAT;t.BindFlags=D3D11_BIND_UNORDERED_ACCESS;
    ComPtr<ID3D11Texture2D> output,readback;check(dev->CreateTexture2D(&t,nullptr,&output));
    ComPtr<ID3D11UnorderedAccessView> uav;check(dev->CreateUnorderedAccessView(output.Get(),nullptr,&uav));
    t.Usage=D3D11_USAGE_STAGING;t.BindFlags=0;t.CPUAccessFlags=D3D11_CPU_ACCESS_READ;
    check(dev->CreateTexture2D(&t,nullptr,&readback));
    t.Width=w;t.Height=h;t.Format=DXGI_FORMAT_R8G8B8A8_UNORM;t.Usage=D3D11_USAGE_DEFAULT;
    t.BindFlags=D3D11_BIND_SHADER_RESOURCE;t.CPUAccessFlags=0;
    for(int shift : {0,8,-8}) {
        ComPtr<ID3D11ShaderResourceView> views[2];
        for(int frame=0;frame<2;++frame) {
            std::vector<uint32_t> pixels(w*h);
            for(int y=0;y<h;++y)for(int x=0;x<w;++x) {
                uint32_t n=uint32_t(std::clamp(x-(frame==0?shift:0),0,w-1))+uint32_t(y)*119u;
                n=(n^(n>>16))*0x7feb352du;n=(n^(n>>15))*0x846ca68bu;
                pixels[y*w+x]=0xff000000u|((n>>24)*0x010101u);
            }
            D3D11_SUBRESOURCE_DATA data{pixels.data(),4*w,0};
            ComPtr<ID3D11Texture2D> texture;check(dev->CreateTexture2D(&t,&data,&texture));
            check(dev->CreateShaderResourceView(texture.Get(),nullptr,&views[frame]));
        }
        ID3D11ShaderResourceView* inputs[]={views[0].Get(),views[1].Get()};
        ctx->CSSetShaderResources(0,2,inputs);
        ctx->CSSetUnorderedAccessViews(0,1,uav.GetAddressOf(),nullptr);
        ctx->Dispatch(cols,rows,1);
        ID3D11UnorderedAccessView* empty=nullptr;ctx->CSSetUnorderedAccessViews(0,1,&empty,nullptr);
        ctx->CopyResource(readback.Get(),output.Get());
        D3D11_MAPPED_SUBRESOURCE map{};check(ctx->Map(readback.Get(),0,D3D11_MAP_READ,0,&map));
        for(int y=0;y<rows;++y)for(int x=0;x<cols;++x) {
            auto v=reinterpret_cast<const float*>((const char*)map.pData+y*map.RowPitch)+2*x;
            if(!std::isfinite(v[0])||!std::isfinite(v[1])||fabs(v[0])>15||fabs(v[1])>15)return 1;
            if(x>=3&&x<cols-3&&y>=3&&y<rows-3&&(v[0]!=-shift||v[1]!=0))return 2;
        }
        ctx->Unmap(readback.Get(),0);
        std::printf("PASS: displacement %d pixels, %d x %d blocks\n",shift,cols,rows);
    }
}
