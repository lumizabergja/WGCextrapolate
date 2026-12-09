#pragma once
#include "jf_original.h"
#include <filesystem>
#include <fstream>
#include <vector>
#include <cmath>
#include <cstring>

namespace jf {
class MouseSemantic {
    static constexpr UINT Stages=12, TableSize=11, FloatCount=27520;
    struct Layer {UINT ci,co,k,d,wo,bo,act,op;int input;bool detail;};
    static constexpr Layer Layers[Stages]={
        {0,8,1,1,0,0,0,0,-1,false},
        {8,24,3,1,0,1728,1,1,0,false},
        {24,32,3,1,1752,8664,1,1,1,false},
        {32,32,3,2,8696,17912,1,1,2,false},
        {32,24,3,1,17944,24856,1,1,3,false},
        {24,5,1,1,24880,25000,0,1,4,false},
        {24,2,1,1,25005,25053,2,1,4,false},
        {0,10,1,1,0,0,0,2,-1,true},
        {10,12,3,1,25055,26135,1,1,7,true},
        {12,12,3,1,26147,27443,1,1,8,true},
        {12,5,1,1,27455,27515,0,1,9,true},
        {0,1,1,1,0,0,0,3,-1,true}};
    struct Constants {
        UINT aw,ah,cw,ch,dw,dh,cin,cout,kernel,dilation,woff,boff,op,sw,sh,activation;
        float ox,oy,mx,my,horizon,center,outputW,outputH;
    };
    static_assert(sizeof(Constants)==96);
    UINT sw_{},sh_{},aw_{},ah_{},cw_{},ch_{},stride_{};
    bool enabled_=false,pending_=false;
    UINT pendingColor_{},cacheColor_{};
    UINT64 pendingGeneration_{},cacheGeneration_{};
    ComPtr<ID3D12Resource> feature_[Stages-1],weights_;
    UINT count_[Stages-1]{};
    ComPtr<ID3D12DescriptorHeap> heap_;
    ComPtr<ID3D12RootSignature> root_;
    ComPtr<ID3D12PipelineState> pso_;
    ID3D12Resource* output_{};
    static constexpr auto FeatureRead=D3D12_RESOURCE_STATE_NON_PIXEL_SHADER_RESOURCE;
    static constexpr auto FeatureWrite=D3D12_RESOURCE_STATE_UNORDERED_ACCESS;
    static constexpr char Shader[]=R"SEMANTIC(
// SHADER_PLACEHOLDER
)SEMANTIC";
    static ComPtr<ID3D12Resource> Feature(ID3D12Device* dev,UINT n){
        D3D12_HEAP_PROPERTIES hp{};hp.Type=D3D12_HEAP_TYPE_DEFAULT;hp.CreationNodeMask=hp.VisibleNodeMask=1;
        D3D12_RESOURCE_DESC td{};td.Dimension=D3D12_RESOURCE_DIMENSION_BUFFER;td.Width=UINT64(n)*4;
        td.Height=1;td.DepthOrArraySize=td.MipLevels=1;td.SampleDesc.Count=1;td.Layout=D3D12_TEXTURE_LAYOUT_ROW_MAJOR;
        td.Flags=D3D12_RESOURCE_FLAG_ALLOW_UNORDERED_ACCESS;
        ComPtr<ID3D12Resource> r;HR(dev->CreateCommittedResource(&hp,D3D12_HEAP_FLAG_NONE,&td,FeatureRead,nullptr,IID_PPV_ARGS(&r)),"MouseSemantic features");return r;
    }
    static void StructuredSrv(ID3D12Device* d,ID3D12Resource* r,UINT n,D3D12_CPU_DESCRIPTOR_HANDLE h){
        D3D12_SHADER_RESOURCE_VIEW_DESC v{};v.Format=DXGI_FORMAT_UNKNOWN;v.ViewDimension=D3D12_SRV_DIMENSION_BUFFER;
        v.Shader4ComponentMapping=D3D12_DEFAULT_SHADER_4_COMPONENT_MAPPING;v.Buffer.NumElements=n?n:1;v.Buffer.StructureByteStride=4;
        d->CreateShaderResourceView(r,&v,h);
    }
    static void StructuredUav(ID3D12Device* d,ID3D12Resource* r,UINT n,D3D12_CPU_DESCRIPTOR_HANDLE h){
        D3D12_UNORDERED_ACCESS_VIEW_DESC v{};v.Format=DXGI_FORMAT_UNKNOWN;v.ViewDimension=D3D12_UAV_DIMENSION_BUFFER;
        v.Buffer.NumElements=n?n:1;v.Buffer.StructureByteStride=4;
        d->CreateUnorderedAccessView(r,nullptr,&v,h);
    }
    static void ImageSrv(ID3D12Device* d,ID3D12Resource* r,DXGI_FORMAT fmt,D3D12_CPU_DESCRIPTOR_HANDLE h){
        D3D12_SHADER_RESOURCE_VIEW_DESC v{};v.Format=fmt;v.ViewDimension=D3D12_SRV_DIMENSION_TEXTURE2D;
        v.Shader4ComponentMapping=D3D12_DEFAULT_SHADER_4_COMPONENT_MAPPING;v.Texture2D.MipLevels=1;d->CreateShaderResourceView(r,&v,h);
    }
    void Dispatch(ID3D12GraphicsCommandList* list,UINT color,UINT stage,float ox,float oy,float mx,float my,float horizon,float center,UINT outW,UINT outH){
        const auto& l=Layers[stage];const bool render=stage==Stages-1;
        const UINT dw=render?sw_:(l.detail?aw_:cw_),dh=render?sh_:(l.detail?ah_:ch_);
        Constants c{aw_,ah_,cw_,ch_,dw,dh,l.ci,l.co,l.k,l.d,l.wo,l.bo,l.op,sw_,sh_,l.act,
                    ox,oy,mx,my,horizon,center,float(outW),float(outH)};
        ID3D12Resource* dest=render?output_:feature_[stage].Get();
        const auto read=render?jf::Read:FeatureRead;
        Barrier(list,dest,read,FeatureWrite);
        auto h=heap_->GetGPUDescriptorHandleForHeapStart();h.ptr+=UINT64(color*Stages+stage)*TableSize*stride_;
        list->SetComputeRootDescriptorTable(0,h);list->SetComputeRoot32BitConstants(1,24,&c,0);
        list->Dispatch((dw+7)/8,(dh+7)/8,l.co);
        Barrier(list,dest,FeatureWrite,read);
    }
public:
    bool Enabled() const{return enabled_;}
    void Init(ID3D12Device* dev,UINT w,UINT h,ID3D12Resource* const colors[2],ID3D12Resource* const flows[2],
              ID3D12Resource* const protection[2],ID3D12Resource* output){
        wchar_t mode[8]{};
        if(!GetEnvironmentVariableW(L"FG_MOUSE_SEMANTIC",mode,8)||mode[0]!=L'1')return;
        sw_=w;sh_=h;output_=output;
        // Low-resolution semantic test; native pixel reconstruction.
        aw_=std::min(320u,w);aw_=std::max(32u,aw_&~1u);
        ah_=std::max(32u,UINT(double(h)*aw_/w)&~1u);
        cw_=aw_/2;ch_=ah_/2;
        wchar_t exe[32768]{};const DWORD n=GetModuleFileNameW(nullptr,exe,32768);
        if(!n||n>=32768)throw std::runtime_error("MouseSemantic executable path unavailable.");
        auto model=std::filesystem::path(exe).parent_path()/L"semantic-weights.bin";
        std::ifstream in(model,std::ios::binary|std::ios::ate);
        if(!in||in.tellg()!=std::streamoff(FloatCount*4))throw std::runtime_error("MouseSemantic weights missing or invalid; place semantic-weights.bin beside FG.exe.");
        in.seekg(0);std::vector<float> data(FloatCount);
        if(!in.read(reinterpret_cast<char*>(data.data()),FloatCount*4))throw std::runtime_error("MouseSemantic weights read failed.");
        for(float v:data)if(!std::isfinite(v))throw std::runtime_error("MouseSemantic nonfinite weights.");
        weights_=jf::Buf(dev,FloatCount*4,D3D12_HEAP_TYPE_UPLOAD,D3D12_RESOURCE_STATE_GENERIC_READ);
        void* ptr=nullptr;D3D12_RANGE empty{0,0};HR(weights_->Map(0,&empty,&ptr),"MouseSemantic weights map");
        std::memcpy(ptr,data.data(),FloatCount*4);weights_->Unmap(0,nullptr);
        for(UINT j=0;j<Stages-1;++j){const auto& l=Layers[j];count_[j]=(l.detail?aw_*ah_:cw_*ch_)*l.co;feature_[j]=Feature(dev,count_[j]);}
        D3D12_DESCRIPTOR_RANGE range[2]{};range[0].RangeType=D3D12_DESCRIPTOR_RANGE_TYPE_SRV;range[0].NumDescriptors=9;
        range[1].RangeType=D3D12_DESCRIPTOR_RANGE_TYPE_UAV;range[1].NumDescriptors=2;range[1].OffsetInDescriptorsFromTableStart=9;
        D3D12_ROOT_PARAMETER p[2]{};p[0].ParameterType=D3D12_ROOT_PARAMETER_TYPE_DESCRIPTOR_TABLE;p[0].DescriptorTable={2,range};
        p[1].ParameterType=D3D12_ROOT_PARAMETER_TYPE_32BIT_CONSTANTS;p[1].Constants.Num32BitValues=24;
        D3D12_STATIC_SAMPLER_DESC sampler{};sampler.Filter=D3D12_FILTER_MIN_MAG_MIP_LINEAR;
        sampler.AddressU=sampler.AddressV=sampler.AddressW=D3D12_TEXTURE_ADDRESS_MODE_CLAMP;sampler.MaxLOD=D3D12_FLOAT32_MAX;
        sampler.MaxAnisotropy=1;sampler.ComparisonFunc=D3D12_COMPARISON_FUNC_ALWAYS;
        D3D12_ROOT_SIGNATURE_DESC rs{};rs.NumParameters=2;rs.pParameters=p;rs.NumStaticSamplers=1;rs.pStaticSamplers=&sampler;
        ComPtr<ID3DBlob> blob,error;HR(D3D12SerializeRootSignature(&rs,D3D_ROOT_SIGNATURE_VERSION_1,&blob,&error),"MouseSemantic root serialize");
        HR(dev->CreateRootSignature(0,blob->GetBufferPointer(),blob->GetBufferSize(),IID_PPV_ARGS(&root_)),"MouseSemantic root");
        ComPtr<ID3DBlob> code,errors;
        HRESULT hr=D3DCompile(Shader,sizeof(Shader)-1,nullptr,nullptr,nullptr,"CSMain","cs_5_0",D3DCOMPILE_OPTIMIZATION_LEVEL3,0,&code,&errors);
        if(FAILED(hr))throw std::runtime_error(std::string("MouseSemantic shader: ")+(errors?static_cast<const char*>(errors->GetBufferPointer()):"compile failed"));
        D3D12_COMPUTE_PIPELINE_STATE_DESC desc{};desc.pRootSignature=root_.Get();desc.CS={code->GetBufferPointer(),code->GetBufferSize()};
        HR(dev->CreateComputePipelineState(&desc,IID_PPV_ARGS(&pso_)),"MouseSemantic PSO");
        D3D12_DESCRIPTOR_HEAP_DESC hd{};hd.Type=D3D12_DESCRIPTOR_HEAP_TYPE_CBV_SRV_UAV;hd.Flags=D3D12_DESCRIPTOR_HEAP_FLAG_SHADER_VISIBLE;hd.NumDescriptors=2*Stages*TableSize;
        HR(dev->CreateDescriptorHeap(&hd,IID_PPV_ARGS(&heap_)),"MouseSemantic descriptors");
        stride_=dev->GetDescriptorHandleIncrementSize(hd.Type);
        for(UINT c=0;c<2;++c)for(UINT j=0;j<Stages;++j){
            auto hnd=heap_->GetCPUDescriptorHandleForHeapStart();hnd.ptr+=UINT64(c*Stages+j)*TableSize*stride_;
            const auto& l=Layers[j];const bool render=j==Stages-1;
            ImageSrv(dev,colors[1-c],colors[1-c]->GetDesc().Format,hnd);hnd.ptr+=stride_;
            ImageSrv(dev,colors[c],colors[c]->GetDesc().Format,hnd);hnd.ptr+=stride_;
            ImageSrv(dev,flows[c],flows[c]->GetDesc().Format,hnd);hnd.ptr+=stride_;
            StructuredSrv(dev,l.input>=0?feature_[l.input].Get():nullptr,l.input>=0?count_[l.input]:1,hnd);hnd.ptr+=stride_;
            StructuredSrv(dev,(j==7||render)?feature_[5].Get():nullptr,count_[5],hnd);hnd.ptr+=stride_;
            StructuredSrv(dev,weights_.Get(),FloatCount,hnd);hnd.ptr+=stride_;
            StructuredSrv(dev,render?feature_[6].Get():nullptr,count_[6],hnd);hnd.ptr+=stride_;
            StructuredSrv(dev,render?feature_[10].Get():nullptr,count_[10],hnd);hnd.ptr+=stride_;
            ImageSrv(dev,render?protection[c]:nullptr,DXGI_FORMAT_R32_FLOAT,hnd);hnd.ptr+=stride_;
            StructuredUav(dev,render?nullptr:feature_[j].Get(),render?1:count_[j],hnd);hnd.ptr+=stride_;
            D3D12_UNORDERED_ACCESS_VIEW_DESC u{};u.ViewDimension=D3D12_UAV_DIMENSION_TEXTURE2D;u.Format=output->GetDesc().Format;
            dev->CreateUnorderedAccessView(render?output:nullptr,nullptr,&u,hnd);
        }
        enabled_=true;
    }
    void Run(ID3D12GraphicsCommandList* list,UINT color,UINT64 generation,float ox,float oy,float mx,float my,float horizon,float center,UINT outW,UINT outH){
        pending_=false;
        ID3D12DescriptorHeap* h[]={heap_.Get()};list->SetDescriptorHeaps(1,h);
        list->SetPipelineState(pso_.Get());list->SetComputeRootSignature(root_.Get());
        if(!generation||cacheGeneration_!=generation||cacheColor_!=color){
            for(UINT j=0;j<Stages-1;++j)Dispatch(list,color,j,0,0,0,0,0,center,outW,outH);
            pending_=true;pendingGeneration_=generation;pendingColor_=color;
        }
        Dispatch(list,color,Stages-1,ox,oy,mx,my,horizon,center,outW,outH);
    }
    // Called only for a command list actually submitted, never for an abandoned one.
    void Submitted(){
        if(pending_){cacheGeneration_=pendingGeneration_;cacheColor_=pendingColor_;pending_=false;}
    }
};
}
