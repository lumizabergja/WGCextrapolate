#pragma once
// External RGB-only camera-separated reprojection. The final raster pass
// gathers from unwarped real history; generated output is used only when
// the mouse model or matching real-pair field is not valid.
#include "jf_original.h"
#include <array>
#include <cmath>
#include <stdexcept>

class V130ProtectedWarp {
    using State=D3D12_RESOURCE_STATES;
    static constexpr State Read=D3D12_RESOURCE_STATE_PIXEL_SHADER_RESOURCE;
    static constexpr UINT Ring=4,TexCount=7;
    ComPtr<ID3D12Resource> real_[2],cache_,rectBuffer_;
    ComPtr<ID3D12RootSignature> root_;
    ComPtr<ID3D12PipelineState> pso_;
    ComPtr<ID3D12DescriptorHeap> srv_;
    ComPtr<ID3D12CommandAllocator> alloc_[Ring];
    ComPtr<ID3D12GraphicsCommandList> list_[Ring];
    ComPtr<ID3D12QueryHeap> queries_;
    ComPtr<ID3D12Resource> readback_;
    UINT64 busy_[Ring]{},hz_{};
    bool pending_[Ring]{};
    double cost_=0;
    UINT stride_{},w_{},h_{},index_{},next_{};
    bool haveReal_{},haveCache_{},cacheIsReal_{};
    static void Barrier(ID3D12GraphicsCommandList* l,ID3D12Resource* r,State a,State b){
        jf::Barrier(l,r,a,b);
    }
    static void Copy(ID3D12GraphicsCommandList* l,ID3D12Resource* dst,ID3D12Resource* src){
        Barrier(l,dst,Read,D3D12_RESOURCE_STATE_COPY_DEST);
        l->CopyResource(dst,src);
        Barrier(l,dst,D3D12_RESOURCE_STATE_COPY_DEST,Read);
    }
public:
    // historyX/Y are measured native-source backward-flow medians.
    // realDx is generated horizon; realDy says the flow matches the current
    // real image. keyThreshold indicates a calibrated raw-mouse prediction.
    struct Params {float dx,dy,historyX,historyY;float tanX,tanY,historyValid,generated;float invW,invH,realDx,realDy;float keyR,keyG,keyB,keyThreshold;};
    static_assert(sizeof(Params)==16*sizeof(float));
    static constexpr const char shader[]=R"V130(
Texture2D<float4> realNow:register(t0);
Texture2D<float4> realOld:register(t1);
Texture2D<float4> ordinaryFG:register(t2);
Texture2D<float2> motion:register(t3);
Texture2D<float> hud:register(t4);
Texture2D<float> staticWeight:register(t5);
Buffer<int> rects:register(t6);
SamplerState bilinear:register(s0);
cbuffer P:register(b0){
 float2 mouseAngle;float2 medianFlow;float2 tanHalf;float flowValid;float generated;
 float2 pixel;float alpha;float matchingFlow;float rectCount;float radius;float feather;float calibrated;
};
struct V{float4 p:SV_Position;float2 uv:TEXCOORD0;};
V VS(uint id:SV_VertexID){
 V o;float2 uv=float2((id<<1)&2,id&2);
 o.p=float4(uv*float2(2,-2)+float2(-1,1),0,1);o.uv=uv;return o;
}
bool Inside(float2 uv){return all(uv>=pixel*.5)&&all(uv<=1-pixel*.5);}
float2 RotateUV(float2 uv,float2 scY,float2 scP){
 float3 r=float3((uv.x*2-1)*tanHalf.x,(1-uv.y*2)*tanHalf.y,1);
 float sy=scY.x,cy=scY.y,sp=scP.x,cp=scP.y;
 float3 q=float3(cy*r.x+sy*sp*r.y+sy*cp*r.z,
                 cp*r.y-sp*r.z,
                 -sy*r.x+cy*sp*r.y+cy*cp*r.z);
 return .5+float2(q.x/tanHalf.x,-q.y/tanHalf.y)*(.5/max(q.z,.001));
}
float2 BackFlow(float2 uv,float2 extent){
 return motion.SampleLevel(bilinear,uv,0)/extent;
}
float2 ObjectFlow(float2 uv,float2 extent,float2 cy,float2 cp){
 return BackFlow(uv,extent)-(RotateUV(uv,cy,cp)-uv);
}
float NativeMask(float2 uv,float2 extent){
 float2 p=uv*extent;
 [loop] for(uint i=0;i<min(uint(rectCount),64u);++i){
   if(p.x>=rects[i*4]&&p.y>=rects[i*4+1]&&p.x<rects[i*4+2]&&p.y<rects[i*4+3])return 1;
 }
 if(radius>0 && length((uv-.5)/pixel)<=radius)return 1;
 if(flowValid<.5)return 0;
 // Temporal HUD and stationary-flow evidence from native motion history.
 float m=hud.SampleLevel(bilinear,uv,0);
 float2 v=motion.SampleLevel(bilinear,uv,0);
 float gg=dot(medianFlow,medianFlow);
 float cameraRelative=(gg>1 && dot(v,medianFlow)<.5*gg)?1:0;
 return max(smoothstep(.65,.95,m),cameraRelative);
}
float Score(float2 q,float2 residual,float2 extent,float2 cy,float2 cp,out float2 source){
 source=q+alpha*residual;
 if(!Inside(source))return 1e6;
 float2 v=BackFlow(source,extent);
 float2 old=source+v;
 if(!Inside(old))return 1e6;
 float2 local=ObjectFlow(source,extent,cy,cp);
 float consistency=length((local-residual)*extent);
 float3 a=realNow.SampleLevel(bilinear,source,0).rgb;
 float3 b=realOld.SampleLevel(bilinear,old,0).rgb;
 return .25*consistency+8*dot(abs(a-b),float3(.2126,.7152,.0722));
}
float4 PSNative(V i):SV_Target{
 float2 uv=i.uv;
 float4 base=realNow.SampleLevel(bilinear,uv,0);
 if(calibrated<.5 || (generated>.5 && matchingFlow<.5)){
   if(generated>.5)return ordinaryFG.SampleLevel(bilinear,uv,0);
   return base;
 }
 uint sw,sh;motion.GetDimensions(sw,sh);float2 extent=float2(sw,sh);
 float hold=NativeMask(uv,extent);
 if(hold>.95)return base;
 float sy,cy,sp,cp;
 sincos(mouseAngle.x,sy,cy);sincos(mouseAngle.y,sp,cp);
 // Inverse-map the output to the last real camera using late raw input.
 float2 q=RotateUV(uv,float2(sy,cy),float2(sp,cp));
 float2 source=q;
 if(generated>.5 && alpha>0 && matchingFlow>.5){
   // The measured backward camera displacement at the optical centre
   // supplies an approximate rotation of the previous real interval.
   float2 oldAngle=atan(medianFlow*2*tanHalf/extent);
   float hsy,hcy,hsp,hcp;
   sincos(oldAngle.x,hsy,hcy);sincos(oldAngle.y,hsp,hcp);
   float2 ry=float2(hsy,hcy),rp=float2(hsp,hcp);
   float2 initial=ObjectFlow(saturate(q),extent,ry,rp);
   float best=Score(q,initial,extent,ry,rp,source);
   float2 support=saturate(source);
   [loop]for(int y=-1;y<=1;++y)
   [loop]for(int x=-1;x<=1;++x){
      float2 at=saturate(support+float2(x,y)*2/extent);
      float2 v=ObjectFlow(at,extent,ry,rp),s;
      float c=Score(q,v,extent,ry,rp,s)+.04+.015*length((v-initial)*extent);
      if(c<best){best=c;source=s;}
   }
   if(best>=1e6)source=q;
 }
 if(!Inside(source))return base;
 // Never drag protected screen-space pixels into the scene.
 if(NativeMask(source,extent)>.95)return base;
 if(matchingFlow>.5 && generated>.5)
   hold=max(hold,staticWeight.SampleLevel(bilinear,uv,0));
 float4 result=realNow.SampleLevel(bilinear,source,0);
 float2 edge=min(source-pixel*.5,1-pixel*.5-source)/pixel;
 float valid=saturate(min(edge.x,edge.y)*.5);
 float distancePx=length((uv-.5)/pixel);
 if(radius>0&&feather>0&&distancePx<radius+feather)
   valid*=smoothstep(radius,radius+feather,distancePx);
 return float4(lerp(base.rgb,result.rgb,valid*(1-saturate(hold))),1);
}
)V130";
    void Init(ID3D12Device* dev,ID3D12Resource* back,bool,ID3D12CommandQueue* queue,
              ID3D12Resource* flow0,ID3D12Resource* flow1,ID3D12Resource* hud0,ID3D12Resource* hud1,
              ID3D12Resource* weight0,ID3D12Resource* weight1){
        auto desc=back->GetDesc();w_=UINT(desc.Width);h_=desc.Height;
        D3D12_HEAP_PROPERTIES hp{};hp.Type=D3D12_HEAP_TYPE_DEFAULT;hp.CreationNodeMask=hp.VisibleNodeMask=1;
        auto color=desc;color.Flags=D3D12_RESOURCE_FLAG_NONE;
        HR(dev->CreateCommittedResource(&hp,D3D12_HEAP_FLAG_NONE,&color,Read,nullptr,IID_PPV_ARGS(&cache_)),"Camera original FG cache");
        for(auto& r:real_)HR(dev->CreateCommittedResource(&hp,D3D12_HEAP_FLAG_NONE,&color,Read,nullptr,IID_PPV_ARGS(&r)),"Camera real history");
        rectBuffer_=jf::Buf(dev,1024,D3D12_HEAP_TYPE_UPLOAD,D3D12_RESOURCE_STATE_GENERIC_READ);
        void* ptr=nullptr;D3D12_RANGE noRead{0,0};HR(rectBuffer_->Map(0,&noRead,&ptr),"Camera rects map");
        memcpy(ptr,jf::rects.data(),1024);rectBuffer_->Unmap(0,nullptr);
        D3D12_DESCRIPTOR_HEAP_DESC hd{};hd.Type=D3D12_DESCRIPTOR_HEAP_TYPE_CBV_SRV_UAV;hd.NumDescriptors=4*TexCount;hd.Flags=D3D12_DESCRIPTOR_HEAP_FLAG_SHADER_VISIBLE;
        HR(dev->CreateDescriptorHeap(&hd,IID_PPV_ARGS(&srv_)),"Camera descriptors");stride_=dev->GetDescriptorHandleIncrementSize(hd.Type);
        auto cpu=srv_->GetCPUDescriptorHandleForHeapStart();
        ID3D12Resource* flows[]={flow0,flow1},*huds[]={hud0,hud1},*weights[]={weight0,weight1};
        for(UINT r=0;r<2;++r)for(UINT f=0;f<2;++f){
            ID3D12Resource* textures[]={real_[r].Get(),real_[1-r].Get(),cache_.Get(),flows[f],huds[f],weights[f]};
            for(auto* t:textures){jf::Srv(dev,t,cpu);cpu.ptr+=stride_;}
            D3D12_SHADER_RESOURCE_VIEW_DESC rd{};rd.Format=DXGI_FORMAT_R32_SINT;rd.ViewDimension=D3D12_SRV_DIMENSION_BUFFER;
            rd.Shader4ComponentMapping=D3D12_DEFAULT_SHADER_4_COMPONENT_MAPPING;rd.Buffer.NumElements=256;
            dev->CreateShaderResourceView(rectBuffer_.Get(),&rd,cpu);cpu.ptr+=stride_;
        }
        D3D12_DESCRIPTOR_RANGE range{};range.RangeType=D3D12_DESCRIPTOR_RANGE_TYPE_SRV;range.NumDescriptors=TexCount;
        D3D12_ROOT_PARAMETER p[2]{};p[0].ParameterType=D3D12_ROOT_PARAMETER_TYPE_DESCRIPTOR_TABLE;p[0].DescriptorTable={1,&range};
        p[1].ParameterType=D3D12_ROOT_PARAMETER_TYPE_32BIT_CONSTANTS;p[1].Constants.Num32BitValues=16;
        D3D12_STATIC_SAMPLER_DESC s{};s.Filter=D3D12_FILTER_MIN_MAG_MIP_LINEAR;s.AddressU=s.AddressV=s.AddressW=D3D12_TEXTURE_ADDRESS_MODE_CLAMP;
        s.MaxLOD=D3D12_FLOAT32_MAX;s.MaxAnisotropy=1;s.ComparisonFunc=D3D12_COMPARISON_FUNC_ALWAYS;
        D3D12_ROOT_SIGNATURE_DESC rd{};rd.NumParameters=2;rd.pParameters=p;rd.NumStaticSamplers=1;rd.pStaticSamplers=&s;rd.Flags=D3D12_ROOT_SIGNATURE_FLAG_ALLOW_INPUT_ASSEMBLER_INPUT_LAYOUT;
        ComPtr<ID3DBlob> b,e;HR(D3D12SerializeRootSignature(&rd,D3D_ROOT_SIGNATURE_VERSION_1,&b,&e),"Camera root signature");
        HR(dev->CreateRootSignature(0,b->GetBufferPointer(),b->GetBufferSize(),IID_PPV_ARGS(&root_)),"Camera root");
        auto compile=[&](const char* entry,const char* target){
            ComPtr<ID3DBlob> code,err;
            auto hr=D3DCompile(shader,sizeof(shader)-1,nullptr,nullptr,nullptr,entry,target,D3DCOMPILE_OPTIMIZATION_LEVEL3,0,&code,&err);
            if(FAILED(hr))throw std::runtime_error(std::string("Camera shader: ")+(err?static_cast<const char*>(err->GetBufferPointer()):entry));
            return code;
        };
        auto vs=compile("VS","vs_5_0"),ps=compile("PSNative","ps_5_0");
        D3D12_GRAPHICS_PIPELINE_STATE_DESC pd{};pd.pRootSignature=root_.Get();pd.VS={vs->GetBufferPointer(),vs->GetBufferSize()};pd.PS={ps->GetBufferPointer(),ps->GetBufferSize()};
        for(auto& rt:pd.BlendState.RenderTarget)rt.RenderTargetWriteMask=D3D12_COLOR_WRITE_ENABLE_ALL;
        pd.SampleMask=UINT_MAX;pd.RasterizerState.FillMode=D3D12_FILL_MODE_SOLID;pd.RasterizerState.CullMode=D3D12_CULL_MODE_NONE;pd.RasterizerState.DepthClipEnable=TRUE;
        pd.DepthStencilState.DepthEnable=FALSE;pd.DepthStencilState.StencilEnable=FALSE;pd.PrimitiveTopologyType=D3D12_PRIMITIVE_TOPOLOGY_TYPE_TRIANGLE;pd.NumRenderTargets=1;pd.RTVFormats[0]=desc.Format;pd.SampleDesc.Count=1;
        HR(dev->CreateGraphicsPipelineState(&pd,IID_PPV_ARGS(&pso_)),"Camera reconstruction PSO");
        for(UINT i=0;i<Ring;++i){
            HR(dev->CreateCommandAllocator(D3D12_COMMAND_LIST_TYPE_DIRECT,IID_PPV_ARGS(&alloc_[i])),"Camera allocator");
            HR(dev->CreateCommandList(0,D3D12_COMMAND_LIST_TYPE_DIRECT,alloc_[i].Get(),nullptr,IID_PPV_ARGS(&list_[i])),"Camera list");
            HR(list_[i]->Close(),"Camera initial close");
        }
        D3D12_QUERY_HEAP_DESC q{};q.Type=D3D12_QUERY_HEAP_TYPE_TIMESTAMP;q.Count=Ring*2;
        if(SUCCEEDED(queue->GetTimestampFrequency(&hz_))&&hz_&&SUCCEEDED(dev->CreateQueryHeap(&q,IID_PPV_ARGS(&queries_))))
            readback_=jf::Buf(dev,Ring*2*sizeof(UINT64),D3D12_HEAP_TYPE_READBACK,D3D12_RESOURCE_STATE_COPY_DEST);
    }
    void ShutdownNative() noexcept {}
    ID3D12Resource* NativeMask()const{return nullptr;} // inactive legacy native path
    bool HasCache()const{return haveCache_;}
    void ResetHistory(){haveReal_=haveCache_=cacheIsReal_=false;}
    bool Available(UINT64 completed)const{for(auto n:busy_)if(n<=completed)return true;return false;}
    UINT64 Oldest()const{UINT64 v=busy_[0];for(auto n:busy_)v=std::min(v,n);return v;}
    LONGLONG PollCost(UINT64 completed,LONGLONG freq){
        if(readback_&&hz_)for(UINT i=0;i<Ring;++i)if(pending_[i]&&busy_[i]<=completed){
            SIZE_T off=SIZE_T(i)*2*sizeof(UINT64);D3D12_RANGE r{off,off+2*sizeof(UINT64)};void* ptr=nullptr;
            if(SUCCEEDED(readback_->Map(0,&r,&ptr))){
                auto* t=reinterpret_cast<const UINT64*>(static_cast<const BYTE*>(ptr)+off);
                if(t[1]>t[0]){double seconds=double(t[1]-t[0])/double(hz_);if(seconds<.1)cost_=std::max(seconds,cost_*.875+seconds*.125);}
                D3D12_RANGE none{0,0};readback_->Unmap(0,&none);
            }
            pending_[i]=false;
        }
        return LONGLONG(cost_*double(freq));
    }
    void Submit(ID3D12CommandQueue* queue,ID3D12Fence* fence,UINT64 signal,ID3D12Resource* back,
                D3D12_CPU_DESCRIPTOR_HANDLE target,bool fresh,bool real,Params p,ID3D12Resource* generatedSource,
                UINT64,bool temporalHudReady){
        UINT slot=Ring;const auto done=fence->GetCompletedValue();
        for(UINT n=0;n<Ring;++n){UINT i=(next_+n)%Ring;if(busy_[i]<=done){slot=i;break;}}
        if(slot==Ring)throw std::runtime_error("Camera compositor allocator unavailable");next_=(slot+1)%Ring;
        auto* l=list_[slot].Get();HR(alloc_[slot]->Reset(),"Camera allocator reset");HR(l->Reset(alloc_[slot].Get(),nullptr),"Camera list reset");
        if(readback_)l->EndQuery(queries_.Get(),D3D12_QUERY_TYPE_TIMESTAMP,slot*2);
        if(fresh){
            if(real){
                Barrier(l,back,D3D12_RESOURCE_STATE_PRESENT,D3D12_RESOURCE_STATE_COPY_SOURCE);
                index_=1-index_;Copy(l,real_[index_].Get(),back);
                if(!haveReal_)Copy(l,real_[1-index_].Get(),back);
                Barrier(l,back,D3D12_RESOURCE_STATE_COPY_SOURCE,D3D12_RESOURCE_STATE_PRESENT);
                haveReal_=true;
            }else{
                if(!generatedSource)throw std::runtime_error("Camera ordinary FG source missing");
                Barrier(l,generatedSource,D3D12_RESOURCE_STATE_COMMON,D3D12_RESOURCE_STATE_COPY_SOURCE);
                Copy(l,cache_.Get(),generatedSource);
                Barrier(l,generatedSource,D3D12_RESOURCE_STATE_COPY_SOURCE,D3D12_RESOURCE_STATE_COMMON);
            }
            cacheIsReal_=real;haveCache_=true;
        }
        // p.keyR stores the chosen completed history slot prior to upload.
        UINT flowIndex=std::min(1u,UINT(std::max(0.f,p.keyR)));
        p.keyR=float(jf::rectCount);p.keyG=float(jf::centerRadius);p.keyB=float(jf::centerFeather);
        p.generated=cacheIsReal_?0.f:1.f;if(cacheIsReal_)p.realDx=0;
        if(!temporalHudReady)p.realDy=0;
        // The old field is never consumed on a mismatched generated anchor.
        if(p.generated>.5f&&p.realDy<.5f)p.historyValid=0;
        const bool unchangedReal=real && (p.keyThreshold<.5f||(p.dx==0.f&&p.dy==0.f));
        if(!unchangedReal){
            Barrier(l,back,D3D12_RESOURCE_STATE_PRESENT,D3D12_RESOURCE_STATE_RENDER_TARGET);
            l->SetPipelineState(pso_.Get());l->SetGraphicsRootSignature(root_.Get());
            ID3D12DescriptorHeap* heaps[]={srv_.Get()};l->SetDescriptorHeaps(1,heaps);
            auto gpu=srv_->GetGPUDescriptorHandleForHeapStart();gpu.ptr+=SIZE_T(index_*2+flowIndex)*TexCount*stride_;
            l->SetGraphicsRootDescriptorTable(0,gpu);l->SetGraphicsRoot32BitConstants(1,16,&p,0);
            D3D12_VIEWPORT vp{0,0,float(w_),float(h_),0,1};D3D12_RECT sc{0,0,LONG(w_),LONG(h_)};
            l->RSSetViewports(1,&vp);l->RSSetScissorRects(1,&sc);l->OMSetRenderTargets(1,&target,FALSE,nullptr);
            l->IASetPrimitiveTopology(D3D_PRIMITIVE_TOPOLOGY_TRIANGLELIST);l->DrawInstanced(3,1,0,0);
            Barrier(l,back,D3D12_RESOURCE_STATE_RENDER_TARGET,D3D12_RESOURCE_STATE_PRESENT);
        }
        if(readback_){l->EndQuery(queries_.Get(),D3D12_QUERY_TYPE_TIMESTAMP,slot*2+1);l->ResolveQueryData(queries_.Get(),D3D12_QUERY_TYPE_TIMESTAMP,slot*2,2,readback_.Get(),UINT64(slot)*2*sizeof(UINT64));pending_[slot]=true;}
        HR(l->Close(),"Camera final close");ID3D12CommandList* cmd[]={l};queue->ExecuteCommandLists(1,cmd);
        HR(queue->Signal(fence,signal),"Camera final fence");busy_[slot]=signal;
    }
};
