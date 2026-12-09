#pragma once
// Independent software optical flow: 35% luma pyramid, patch inverse search,
// inverse-compositional refinement, photometric densification and median filter.
// No optical-flow accelerator, CPU image copies, or proprietary shader code.
#include "jf_original.h"
namespace jf {
class SoftwareFlow {
    static constexpr UINT Levels=4;
    struct Size { UINT w,h; };
    Size sizes_[Levels]{}, grids_[Levels]{};
    ComPtr<ID3D12Resource> gray_[2][Levels],patch_[Levels],dense_,result_;
    ComPtr<ID3D12RootSignature> root_;
    ComPtr<ID3D12PipelineState> down_,search_,densePSO_,median_;
    ComPtr<ID3D12DescriptorHeap> heap_;
    UINT stride_{};
    static constexpr UINT Tables=8+2*(Levels+2);
    static constexpr char shader_[]=R"SOFTFLOW(
Texture2D<float> a:register(t0);
Texture2D<float> b:register(t1);
Texture2D<float2> prior:register(t2);
#if FLOW_OUTPUT
RWTexture2D<float2> flow:register(u0);
#else
RWTexture2D<float> luma:register(u0);
#endif
SamplerState samp:register(s0);
cbuffer Params:register(b0){uint w,h,iw,ih,hasPrior,pad0,pad1,pad2;};
float2 Pixel(){return 1.0/float2(iw,ih);}
float2 At(uint2 p){return (float2(p)+0.5)/float2(w,h);}
#if !FLOW_OUTPUT
[numthreads(8,8,1)]
void Down(uint3 id:SV_DispatchThreadID){
 if(id.x>=w||id.y>=h)return;
 float2 uv=At(id.xy), d=0.25/float2(w,h);
 luma[id.xy]=0.25*(a.SampleLevel(samp,uv+d,0)+a.SampleLevel(samp,uv-d,0)+
 a.SampleLevel(samp,uv+float2(d.x,-d.y),0)+a.SampleLevel(samp,uv+float2(-d.x,d.y),0));
}
#else
float Cost(float2 p,float2 v){
 float2 px=Pixel();float err=0;
 [unroll] for(int y=-1;y<=1;++y)
 [unroll] for(int x=-1;x<=1;++x){
  float2 q=p+float2(x,y)*px*2.0;
  float2 r=q+v;
  float e=a.SampleLevel(samp,q,0)-b.SampleLevel(samp,r,0);
  err+=abs(e);
 }
 return err/9.0+0.002*length(v/px);
}
[numthreads(8,8,1)]
void Search(uint3 id:SV_DispatchThreadID){
 if(id.x>=w||id.y>=h)return;
 float2 p=At(id.xy),px=Pixel();
 float2 start=0;
 [branch] if(hasPrior)start=prior.SampleLevel(samp,p,0);
 float2 v=start;float best=Cost(p,v);
 float stepSize=hasPrior?1.5:4.0;
 [loop] for(int y=-1;y<=1;++y)
 [loop] for(int x=-1;x<=1;++x){
   float2 q=start+float2(x,y)*px*stepSize;
   float cost=Cost(p,q);
   if(cost<best){best=cost;v=q;}
 }
 // Fixed template Jacobian (inverse compositional translation).
 // A regularized 2x2 normal matrix makes flat and aperture patches stable.
 float2 grad[9];float tmpl[9];float2 loc[9];
 float xx=0.0005,xy=0,yy=0.0005;
 [unroll] for(int k=0;k<9;++k){
  float2 q=p+float2(k%3-1,k/3-1)*px*2.0;
  loc[k]=q;tmpl[k]=a.SampleLevel(samp,q,0);
  float gx=(a.SampleLevel(samp,q+float2(px.x,0),0)-a.SampleLevel(samp,q-float2(px.x,0),0))*0.5;
  float gy=(a.SampleLevel(samp,q+float2(0,px.y),0)-a.SampleLevel(samp,q-float2(0,px.y),0))*0.5;
  grad[k]=float2(gx,gy);xx+=gx*gx;xy+=gx*gy;yy+=gy*gy;
 }
 float det=xx*yy-xy*xy;
 [loop] for(int iter=0;iter<3;++iter){
   float2 rhs=0;
   [unroll] for(int k=0;k<9;++k){
     float residual=b.SampleLevel(samp,loc[k]+v,0)-tmpl[k];
     rhs+=grad[k]*residual;
   }
   float2 delta=float2(yy*rhs.x-xy*rhs.y,xx*rhs.y-xy*rhs.x)/max(det,1e-8);
   float2 candidate=v-clamp(delta,-2.0,2.0)*px;
   float err=Cost(p,candidate);
   if(err<best){v=candidate;best=err;}else break;
 }
 flow[id.xy]=clamp(v,-0.25,0.25);
}
[numthreads(8,8,1)]
void Densify(uint3 id:SV_DispatchThreadID){
 if(id.x>=w||id.y>=h)return;
 float2 p=At(id.xy);
 uint gw,gh;prior.GetDimensions(gw,gh);
 float2 grid=float2(gw,gh),q=p*grid-0.5,f=frac(q);
 int2 base=int2(floor(q));
 float lum=a.SampleLevel(samp,p,0);
 float2 sum=0;float total=0;
 [unroll] for(int y=0;y<2;++y)
 [unroll] for(int x=0;x<2;++x){
   int2 c=clamp(base+int2(x,y),int2(0,0),int2(gw-1,gh-1));
   float2 v=prior.Load(int3(c,0));
   float2 old=p+v;
   float e=abs(b.SampleLevel(samp,old,0)-lum);
   float weight=(x?f.x:1-f.x)*(y?f.y:1-f.y);
   weight/=0.02+e;
   if(any(old<0)||any(old>1))weight*=0.05;
   sum+=v*weight;total+=weight;
 }
 flow[id.xy]=sum/max(total,1e-6);
}
[numthreads(8,8,1)]
void Median(uint3 id:SV_DispatchThreadID){
 if(id.x>=w||id.y>=h)return;
 float xs[9],ys[9];
 [unroll] for(int k=0;k<9;++k){
  int2 p=clamp(int2(id.xy)+int2(k%3-1,k/3-1),int2(0,0),int2(w-1,h-1));
  float2 v=prior.Load(int3(p,0));xs[k]=v.x;ys[k]=v.y;
 }
 [unroll] for(int i=0;i<5;++i)
 [unroll] for(int j=i+1;j<9;++j){
  float x=xs[i],y=ys[i];xs[i]=min(x,xs[j]);xs[j]=max(x,xs[j]);
  ys[i]=min(y,ys[j]);ys[j]=max(y,ys[j]);
 }
 flow[id.xy]=float2(xs[4],ys[4]);
}
#endif
)SOFTFLOW";
    void PSO(ID3D12Device* d,const char* entry,bool flow,ComPtr<ID3D12PipelineState>& out){
        D3D_SHADER_MACRO macros[]={{"FLOW_OUTPUT",flow?"1":"0"},{nullptr,nullptr}};
        ComPtr<ID3DBlob> code,err;
        HRESULT hr=D3DCompile(shader_,sizeof(shader_)-1,nullptr,macros,nullptr,entry,"cs_5_0",D3DCOMPILE_OPTIMIZATION_LEVEL3,0,&code,&err);
        if(FAILED(hr))throw std::runtime_error(std::string("Software flow ")+entry+": "+(err?static_cast<const char*>(err->GetBufferPointer()):"compile failed"));
        D3D12_COMPUTE_PIPELINE_STATE_DESC desc{};desc.pRootSignature=root_.Get();desc.CS={code->GetBufferPointer(),code->GetBufferSize()};
        HR(d->CreateComputePipelineState(&desc,IID_PPV_ARGS(&out)),"Software flow PSO");
    }
    void Bind(ID3D12Device* d,UINT table,ID3D12Resource* a,ID3D12Resource* b,ID3D12Resource* p,ID3D12Resource* dst){
        auto cpu=heap_->GetCPUDescriptorHandleForHeapStart();cpu.ptr+=SIZE_T(table)*4*stride_;
        Srv(d,a,cpu);cpu.ptr+=stride_;Srv(d,b,cpu);cpu.ptr+=stride_;
        if(p)Srv(d,p,cpu);else {
            D3D12_SHADER_RESOURCE_VIEW_DESC n{};n.Format=DXGI_FORMAT_R32G32_FLOAT;n.ViewDimension=D3D12_SRV_DIMENSION_TEXTURE2D;n.Shader4ComponentMapping=D3D12_DEFAULT_SHADER_4_COMPONENT_MAPPING;n.Texture2D.MipLevels=1;
            d->CreateShaderResourceView(nullptr,&n,cpu);
        }
        cpu.ptr+=stride_;Uav(d,dst,cpu);
    }
    void Run(ID3D12GraphicsCommandList* l,UINT table,ID3D12PipelineState* p,ID3D12Resource* dst,Size out,Size img,bool coarse=false){
        Barrier(l,dst,Read,D3D12_RESOURCE_STATE_UNORDERED_ACCESS);
        l->SetPipelineState(p);l->SetComputeRootSignature(root_.Get());
        ID3D12DescriptorHeap* heaps[]={heap_.Get()};l->SetDescriptorHeaps(1,heaps);
        auto gpu=heap_->GetGPUDescriptorHandleForHeapStart();gpu.ptr+=UINT64(table)*4*stride_;
        l->SetComputeRootDescriptorTable(0,gpu);
        const UINT args[8]={out.w,out.h,img.w,img.h,coarse?1u:0u,0,0,0};
        l->SetComputeRoot32BitConstants(1,8,args,0);l->Dispatch((out.w+7)/8,(out.h+7)/8,1);
        Barrier(l,dst,D3D12_RESOURCE_STATE_UNORDERED_ACCESS,Read);
    }
public:
    void Init(ID3D12Device* d,UINT w,UINT h,ID3D12Resource* g0,ID3D12Resource* g1){
        sizes_[0]={std::max(1u,(w*35+99)/100),std::max(1u,(h*35+99)/100)};
        for(UINT i=1;i<Levels;++i)sizes_[i]={std::max(1u,(sizes_[i-1].w+1)/2),std::max(1u,(sizes_[i-1].h+1)/2)};
        for(UINT i=0;i<Levels;++i){
            grids_[i]={(sizes_[i].w+3)/4,(sizes_[i].h+3)/4};
            for(UINT j=0;j<2;++j)gray_[j][i]=Tex(d,sizes_[i].w,sizes_[i].h,DXGI_FORMAT_R8_UNORM);
            patch_[i]=Tex(d,grids_[i].w,grids_[i].h,DXGI_FORMAT_R32G32_FLOAT);
        }
        dense_=Tex(d,sizes_[0].w,sizes_[0].h,DXGI_FORMAT_R32G32_FLOAT);
        result_=Tex(d,sizes_[0].w,sizes_[0].h,DXGI_FORMAT_R32G32_FLOAT);
        D3D12_DESCRIPTOR_RANGE ranges[2]{};
        ranges[0].RangeType=D3D12_DESCRIPTOR_RANGE_TYPE_SRV;ranges[0].NumDescriptors=3;
        ranges[1].RangeType=D3D12_DESCRIPTOR_RANGE_TYPE_UAV;ranges[1].NumDescriptors=1;ranges[1].OffsetInDescriptorsFromTableStart=3;
        D3D12_ROOT_PARAMETER p[2]{};p[0].ParameterType=D3D12_ROOT_PARAMETER_TYPE_DESCRIPTOR_TABLE;p[0].DescriptorTable={2,ranges};
        p[1].ParameterType=D3D12_ROOT_PARAMETER_TYPE_32BIT_CONSTANTS;p[1].Constants.Num32BitValues=8;
        D3D12_STATIC_SAMPLER_DESC sampler{};sampler.Filter=D3D12_FILTER_MIN_MAG_MIP_LINEAR;sampler.AddressU=sampler.AddressV=sampler.AddressW=D3D12_TEXTURE_ADDRESS_MODE_CLAMP;sampler.MaxAnisotropy=1;sampler.ComparisonFunc=D3D12_COMPARISON_FUNC_ALWAYS;sampler.MaxLOD=D3D12_FLOAT32_MAX;
        D3D12_ROOT_SIGNATURE_DESC rs{};rs.NumParameters=2;rs.pParameters=p;rs.NumStaticSamplers=1;rs.pStaticSamplers=&sampler;
        ComPtr<ID3DBlob> b,e;HR(D3D12SerializeRootSignature(&rs,D3D_ROOT_SIGNATURE_VERSION_1,&b,&e),"Software flow root");
        HR(d->CreateRootSignature(0,b->GetBufferPointer(),b->GetBufferSize(),IID_PPV_ARGS(&root_)),"Software flow signature");
        PSO(d,"Down",false,down_);PSO(d,"Search",true,search_);PSO(d,"Densify",true,densePSO_);PSO(d,"Median",true,median_);
        D3D12_DESCRIPTOR_HEAP_DESC hd{};hd.Type=D3D12_DESCRIPTOR_HEAP_TYPE_CBV_SRV_UAV;hd.Flags=D3D12_DESCRIPTOR_HEAP_FLAG_SHADER_VISIBLE;hd.NumDescriptors=Tables*4;
        HR(d->CreateDescriptorHeap(&hd,IID_PPV_ARGS(&heap_)),"Software flow descriptors");stride_=d->GetDescriptorHandleIncrementSize(hd.Type);
        ID3D12Resource* full[]={g0,g1};
        for(UINT c=0;c<2;++c){
            for(UINT i=0;i<Levels;++i){
                auto* source=i?gray_[c][i-1].Get():full[c];
                Bind(d,c*Levels+i,source,source,nullptr,gray_[c][i].Get());
            }
            UINT base=8+c*(Levels+2);
            for(UINT i=0;i<Levels;++i)
                Bind(d,base+i,gray_[c][i].Get(),gray_[1-c][i].Get(),i+1<Levels?patch_[i+1].Get():nullptr,patch_[i].Get());
            Bind(d,base+Levels,gray_[c][0].Get(),gray_[1-c][0].Get(),patch_[0].Get(),dense_.Get());
            Bind(d,base+Levels+1,gray_[c][0].Get(),gray_[1-c][0].Get(),dense_.Get(),result_.Get());
        }
    }
    ID3D12Resource* Result()const{return result_.Get();}
    void Record(ID3D12GraphicsCommandList* l,UINT c){
        for(UINT j=0;j<2;++j)for(UINT i=0;i<Levels;++i)
            Run(l,j*Levels+i,down_.Get(),gray_[j][i].Get(),sizes_[i],sizes_[i]);
        UINT base=8+c*(Levels+2);
        for(UINT i=Levels;i-->0;)Run(l,base+i,search_.Get(),patch_[i].Get(),grids_[i],sizes_[i],i+1<Levels);
        Run(l,base+Levels,densePSO_.Get(),dense_.Get(),sizes_[0],sizes_[0]);
        Run(l,base+Levels+1,median_.Get(),result_.Get(),sizes_[0],sizes_[0]);
    }
};
}
