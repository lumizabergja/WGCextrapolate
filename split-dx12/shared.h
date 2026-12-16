#pragma once
#define WIN32_LEAN_AND_MEAN
#define NOMINMAX
#include <windows.h>
#include <d3d12.h>
#include <dxgi1_6.h>
#include <wrl/client.h>
#include <stdexcept>
#include <string>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <type_traits>
using Microsoft::WRL::ComPtr;
inline void hr(HRESULT h){if(FAILED(h)){char b[48];snprintf(b,sizeof b,"HRESULT 0x%08X",unsigned(h));throw std::runtime_error(b);}}
inline void require(bool b,const char* msg){if(!b)throw std::runtime_error(msg);}
struct Handle{HANDLE h{};Handle()=default;Handle(const Handle&)=delete;Handle& operator=(const Handle&)=delete;~Handle(){if(h)CloseHandle(h);}};
template<class T> struct Mapping{
    Handle file; T* p{};
    ~Mapping(){if(p)UnmapViewOfFile(p);}
    void open(const std::wstring& name,bool create){
        file.h=create?CreateFileMappingW(INVALID_HANDLE_VALUE,nullptr,PAGE_READWRITE,0,sizeof(T),name.c_str()):
            OpenFileMappingW(FILE_MAP_ALL_ACCESS,FALSE,name.c_str());
        require(file.h!=nullptr,"Session mapping unavailable");
        p=static_cast<T*>(MapViewOfFile(file.h,FILE_MAP_ALL_ACCESS,0,0,sizeof(T)));
        require(p!=nullptr,"MapViewOfFile failed");
    }
};
constexpr wchar_t directoryName[]=L"Local\\FG.SplitDX12.Directory.v1";
constexpr int slots=3;
enum SlotState:LONG{FREE=0,WRITING=1,READY=2,READING=3};
struct alignas(8) Slot {volatile LONG state;LONG pad;volatile LONG64 seq;volatile LONG64 point;};
struct alignas(8) Directory {volatile LONG64 generation;};
struct Session {
    DWORD owner,pid,width,height,stride; DWORD version;
    UINT64 hwnd,capacity; LUID adapter; Slot slot[slots];
};
inline LONG load(volatile LONG* v){return InterlockedCompareExchange(v,0,0);}
inline LONG64 load64(volatile LONG64* v){return InterlockedCompareExchange64(v,0,0);}
inline bool cas(volatile LONG* v,LONG old,LONG next){return InterlockedCompareExchange(v,next,old)==old;}
inline std::wstring name(LONG64 generation,const wchar_t* part,int index=-1){
    std::wstring s=L"Local\\FG.SplitDX12."+std::to_wstring(generation)+L"."+part;
    if(index>=0)s+=std::to_wstring(index);return s;
}
inline ComPtr<ID3D12Device> makeDevice(LUID luid,ComPtr<IDXGIFactory4>& factory){
    hr(CreateDXGIFactory1(IID_PPV_ARGS(&factory)));
    ComPtr<IDXGIAdapter1> adapter;
    hr(factory->EnumAdapterByLuid(luid,IID_PPV_ARGS(&adapter)));
    ComPtr<ID3D12Device> device;
    hr(D3D12CreateDevice(adapter.Get(),D3D_FEATURE_LEVEL_11_0,IID_PPV_ARGS(&device)));return device;
}
inline D3D12_RESOURCE_DESC bufferDesc(UINT64 size){
    D3D12_RESOURCE_DESC d{};d.Dimension=D3D12_RESOURCE_DIMENSION_BUFFER;d.Width=(size+3)&~UINT64(3);
    d.Height=1;d.DepthOrArraySize=1;d.MipLevels=1;d.SampleDesc.Count=1;
    d.Layout=D3D12_TEXTURE_LAYOUT_ROW_MAJOR;d.Flags=D3D12_RESOURCE_FLAG_ALLOW_UNORDERED_ACCESS;return d;
}
inline void barrier(ID3D12GraphicsCommandList* list,ID3D12Resource* r,D3D12_RESOURCE_STATES from,D3D12_RESOURCE_STATES to){
    D3D12_RESOURCE_BARRIER b{};b.Type=D3D12_RESOURCE_BARRIER_TYPE_TRANSITION;
    b.Transition.pResource=r;b.Transition.Subresource=D3D12_RESOURCE_BARRIER_ALL_SUBRESOURCES;
    b.Transition.StateBefore=from;b.Transition.StateAfter=to;list->ResourceBarrier(1,&b);
}
inline bool ownerAlive(HANDLE h){return h&&WaitForSingleObject(h,0)==WAIT_TIMEOUT;}
