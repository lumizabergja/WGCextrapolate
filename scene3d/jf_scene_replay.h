#pragma once
// Explicit offline native NGX geometry replay. No game hooks or live capture.
#include "justflow-native-latewarp.h"
#include <dxgi1_4.h>
#include <array>
#include <fstream>
#include <limits>
namespace jf_scene {
inline void Need(bool b,const char* message){if(!b)throw std::runtime_error(message);}
inline std::vector<unsigned char> Read(const std::filesystem::path& file,size_t size){
    Need(std::filesystem::file_size(file)==size,"Scene replay file size mismatch");
    std::vector<unsigned char> data(size);
    std::ifstream f(file,std::ios::binary);
    Need(bool(f.read(reinterpret_cast<char*>(data.data()),static_cast<std::streamsize>(size))),"Scene replay read failed");
    return data;
}
inline ComPtr<ID3D12Resource> Buffer(ID3D12Device* d,UINT64 size,D3D12_HEAP_TYPE type,D3D12_RESOURCE_STATES state){
    D3D12_HEAP_PROPERTIES hp{};hp.Type=type;hp.CreationNodeMask=hp.VisibleNodeMask=1;
    D3D12_RESOURCE_DESC desc{};desc.Dimension=D3D12_RESOURCE_DIMENSION_BUFFER;desc.Width=size;
    desc.Height=1;desc.DepthOrArraySize=desc.MipLevels=1;desc.SampleDesc.Count=1;desc.Layout=D3D12_TEXTURE_LAYOUT_ROW_MAJOR;
    ComPtr<ID3D12Resource> r;
    HR(d->CreateCommittedResource(&hp,D3D12_HEAP_FLAG_NONE,&desc,state,nullptr,IID_PPV_ARGS(&r)),"Scene replay buffer");
    return r;
}
inline void ReplayTransition(ID3D12GraphicsCommandList* l,ID3D12Resource* r,D3D12_RESOURCE_STATES from,D3D12_RESOURCE_STATES to){
    D3D12_RESOURCE_BARRIER b{};b.Type=D3D12_RESOURCE_BARRIER_TYPE_TRANSITION;
    b.Transition={r,D3D12_RESOURCE_BARRIER_ALL_SUBRESOURCES,from,to};l->ResourceBarrier(1,&b);
}
struct Uploaded{ComPtr<ID3D12Resource> tex,upload;};
inline Uploaded Texture(ID3D12Device* d,ID3D12GraphicsCommandList* l,UINT w,UINT h,DXGI_FORMAT fmt,UINT pixelBytes,const std::vector<unsigned char>& data){
    D3D12_HEAP_PROPERTIES hp{};hp.Type=D3D12_HEAP_TYPE_DEFAULT;hp.CreationNodeMask=hp.VisibleNodeMask=1;
    D3D12_RESOURCE_DESC desc{};desc.Dimension=D3D12_RESOURCE_DIMENSION_TEXTURE2D;desc.Width=w;desc.Height=h;
    desc.DepthOrArraySize=desc.MipLevels=1;desc.Format=fmt;desc.SampleDesc.Count=1;
    Uploaded result;
    HR(d->CreateCommittedResource(&hp,D3D12_HEAP_FLAG_NONE,&desc,D3D12_RESOURCE_STATE_COPY_DEST,nullptr,IID_PPV_ARGS(&result.tex)),"Scene replay texture");
    D3D12_PLACED_SUBRESOURCE_FOOTPRINT layout{};UINT rows=0;UINT64 rowSize=0,total=0;
    d->GetCopyableFootprints(&desc,0,1,0,&layout,&rows,&rowSize,&total);
    Need(rows==h&&rowSize==UINT64(w)*pixelBytes&&data.size()==size_t(w)*h*pixelBytes,"Scene replay texture extent mismatch");
    result.upload=Buffer(d,total,D3D12_HEAP_TYPE_UPLOAD,D3D12_RESOURCE_STATE_GENERIC_READ);
    void* mapped=nullptr;D3D12_RANGE noRead{0,0};HR(result.upload->Map(0,&noRead,&mapped),"Scene replay upload map");
    for(UINT y=0;y<h;++y)memcpy(static_cast<unsigned char*>(mapped)+layout.Offset+UINT64(y)*layout.Footprint.RowPitch,
        data.data()+size_t(y)*size_t(rowSize),size_t(rowSize));
    result.upload->Unmap(0,nullptr);
    D3D12_TEXTURE_COPY_LOCATION src{};src.pResource=result.upload.Get();src.Type=D3D12_TEXTURE_COPY_TYPE_PLACED_FOOTPRINT;src.PlacedFootprint=layout;
    D3D12_TEXTURE_COPY_LOCATION dst{};dst.pResource=result.tex.Get();dst.Type=D3D12_TEXTURE_COPY_TYPE_SUBRESOURCE_INDEX;
    l->CopyTextureRegion(&dst,0,0,0,&src,nullptr);
    ReplayTransition(l,result.tex.Get(),D3D12_RESOURCE_STATE_COPY_DEST,D3D12_RESOURCE_STATE_NON_PIXEL_SHADER_RESOURCE);
    return result;
}
inline void Wait(ID3D12Device* d,ID3D12CommandQueue* q){
    ComPtr<ID3D12Fence> f;HR(d->CreateFence(0,D3D12_FENCE_FLAG_NONE,IID_PPV_ARGS(&f)),"Scene replay fence");
    HR(q->Signal(f.Get(),1),"Scene replay signal");
    if(f->GetCompletedValue()<1){
        HANDLE event=CreateEventW(nullptr,FALSE,FALSE,nullptr);Need(event!=nullptr,"Scene replay fence event");
        const HRESULT hr=f->SetEventOnCompletion(1,event);
        const DWORD result=SUCCEEDED(hr)?WaitForSingleObject(event,30000):WAIT_FAILED;
        CloseHandle(event);Need(result==WAIT_OBJECT_0,"Scene replay GPU wait failed");
    }
}
inline void Run(const std::filesystem::path& dir){
    UINT w=0,h=0;std::ifstream extent(dir/"extent.txt");Need(bool(extent>>w>>h)&&w>=32&&h>=32&&w<=4096&&h<=4096,"Invalid scene extent");
    const size_t pixels=size_t(w)*h;
    const auto rgb=Read(dir/"color.rgba",pixels*4),depth=Read(dir/"depth-ndc.f32",pixels*4),
        motion=Read(dir/"motion.f16x2",pixels*4),mask=Read(dir/"no-warp.u8",pixels);
    auto matrices=Read(dir/"matrices.f32",48*sizeof(float));
    std::array<float,48> m{};memcpy(m.data(),matrices.data(),matrices.size());
    for(size_t i=0;i<pixels;++i){float z;memcpy(&z,depth.data()+4*i,4);Need(std::isfinite(z)&&z>=0&&z<=1,"Invalid projected depth");}
    ComPtr<IDXGIFactory4> factory;
    HR(CreateDXGIFactory1(IID_PPV_ARGS(&factory)),"Scene replay DXGI factory");
    ComPtr<ID3D12Device> dev;
    for(UINT i=0;;++i){ComPtr<IDXGIAdapter1> a;const auto status=factory->EnumAdapters1(i,&a);if(status==DXGI_ERROR_NOT_FOUND)break;
        HR(status,"Scene replay enumerate adapter");DXGI_ADAPTER_DESC1 desc{};HR(a->GetDesc1(&desc),"Scene replay adapter description");
        if(desc.VendorId==0x10de&&!(desc.Flags&DXGI_ADAPTER_FLAG_SOFTWARE)&&SUCCEEDED(D3D12CreateDevice(a.Get(),D3D_FEATURE_LEVEL_11_0,IID_PPV_ARGS(&dev))))break;
    }
    Need(dev.Get()!=nullptr,"No NVIDIA D3D12 adapter");
    ComPtr<ID3D12CommandQueue> queue;D3D12_COMMAND_QUEUE_DESC q{};q.Type=D3D12_COMMAND_LIST_TYPE_DIRECT;
    HR(dev->CreateCommandQueue(&q,IID_PPV_ARGS(&queue)),"Scene replay queue");
    JfNativeLatewarp native;native.Init(dev.Get(),queue.Get(),w,h,w,h);
    ComPtr<ID3D12CommandAllocator> a;ComPtr<ID3D12GraphicsCommandList> l;
    HR(dev->CreateCommandAllocator(D3D12_COMMAND_LIST_TYPE_DIRECT,IID_PPV_ARGS(&a)),"Scene replay allocator");
    HR(dev->CreateCommandList(0,D3D12_COMMAND_LIST_TYPE_DIRECT,a.Get(),nullptr,IID_PPV_ARGS(&l)),"Scene replay command list");
    auto c=Texture(dev.Get(),l.Get(),w,h,DXGI_FORMAT_R8G8B8A8_UNORM,4,rgb);
    auto z=Texture(dev.Get(),l.Get(),w,h,DXGI_FORMAT_R32_FLOAT,4,depth);
    auto mv=Texture(dev.Get(),l.Get(),w,h,DXGI_FORMAT_R16G16_FLOAT,4,motion);
    auto hold=Texture(dev.Get(),l.Get(),w,h,DXGI_FORMAT_R8_UNORM,1,mask);
    JfNativeLatewarp::SceneInput scene{z.tex.Get(),mv.tex.Get(),m.data(),m.data()+16,m.data()+32};
    native.Evaluate(l.Get(),c.tex.Get(),hold.tex.Get(),0,0,1,1,&scene);
    auto* out=native.Output();const auto desc=out->GetDesc();
    D3D12_PLACED_SUBRESOURCE_FOOTPRINT layout{};UINT rows=0;UINT64 row=0,total=0;
    dev->GetCopyableFootprints(&desc,0,1,0,&layout,&rows,&row,&total);
    Need(rows==h&&row==UINT64(w)*4,"Scene replay output extent");
    auto readback=Buffer(dev.Get(),total,D3D12_HEAP_TYPE_READBACK,D3D12_RESOURCE_STATE_COPY_DEST);
    ReplayTransition(l.Get(),out,D3D12_RESOURCE_STATE_UNORDERED_ACCESS,D3D12_RESOURCE_STATE_COPY_SOURCE);
    D3D12_TEXTURE_COPY_LOCATION src{};src.pResource=out;src.Type=D3D12_TEXTURE_COPY_TYPE_SUBRESOURCE_INDEX;
    D3D12_TEXTURE_COPY_LOCATION dst{};dst.pResource=readback.Get();dst.Type=D3D12_TEXTURE_COPY_TYPE_PLACED_FOOTPRINT;dst.PlacedFootprint=layout;
    l->CopyTextureRegion(&dst,0,0,0,&src,nullptr);
    ReplayTransition(l.Get(),out,D3D12_RESOURCE_STATE_COPY_SOURCE,D3D12_RESOURCE_STATE_UNORDERED_ACCESS);
    HR(l->Close(),"Scene replay close");ID3D12CommandList* lists[]={l.Get()};queue->ExecuteCommandLists(1,lists);Wait(dev.Get(),queue.Get());
    void* mapped=nullptr;D3D12_RANGE range{0,SIZE_T(total)};
    HR(readback->Map(0,&range,&mapped),"Scene replay map");
    std::ofstream output(dir/"warped.rgba",std::ios::binary);
    for(UINT y=0;y<h;++y)output.write(reinterpret_cast<const char*>(mapped)+layout.Offset+UINT64(y)*layout.Footprint.RowPitch,std::streamsize(row));
    D3D12_RANGE none{0,0};readback->Unmap(0,&none);Need(bool(output),"Scene replay output write failed");
}
inline int TryReplay(){
    wchar_t path[32768]{};const DWORD n=GetEnvironmentVariableW(L"FG_SCENE_REPLAY",path,DWORD(sizeof(path)/sizeof(path[0])));
    if(!n)return -1;
    if(n>=sizeof(path)/sizeof(path[0]))return 1;
    const std::filesystem::path dir(path);
    // No fallback to flat-depth input.
    try{std::filesystem::remove(dir/"warped.rgba");Run(dir);
        std::ofstream(dir/"replay-result.txt")<<"NGX geometry registration, evaluation and GPU readback completed. Visual accuracy not validated.\n";return 0;}
    catch(const std::exception& e){std::ofstream(dir/"replay-result.txt")<<"FAILED: "<<e.what()<<"\n";return 1;}
}
}
