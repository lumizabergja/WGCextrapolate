from pathlib import Path
import re
root=Path("fg/source")
def sub(s,a,b):
    assert s.count(a)==1, "anchor mismatch: "+a[:100]
    return s.replace(a,b,1)
def edit(name,f):
    p=root/name;p.write_text(f(p.read_text(encoding="utf-8")),encoding="utf-8")

# Raster adapter for original warp.hlsl. Same exact five-tap luma
# hypothesis, actual R8 gray textures and manual rect pinning.
def warp(s):
    s=sub(s,'#include "dlss_bridge.h"','#include "dlss_bridge.h"\n#include "jf_original.h"')
    s=sub(s,"ComPtr<ID3D12Resource> color_[2],flowHistory_[2];",
      "ComPtr<ID3D12Resource> color_[2],flowHistory_[2],gray_[2],grid_[2],readback_[2],rectBuffer_;\n    jf::Compute grayPass_,gridPass_;bool observe_{};")
    s=sub(s,"ID3D12Resource* compact,UINT flowW,UINT flowH) {","ID3D12Resource* compact,UINT flowW,UINT flowH,bool observe) {\n        observe_=observe;")
    s=sub(s,"range.NumDescriptors=4;","range.NumDescriptors=5;")
    s=sub(s,"auto md=td;md.Width=flowW_;md.Height=flowH_;md.Format=DXGI_FORMAT_R16G16_FLOAT;",
      "auto md=td;md.Width=w_;md.Height=h_;md.Format=DXGI_FORMAT_R16G16_FLOAT;")
    s=sub(s,"        D3D12_DESCRIPTOR_HEAP_DESC hd{};",'''        grayPass_.Init(dev,jf::grayShader,6,2);
        if(observe_)gridPass_.Init(dev,jf::mvgridShader,2,2);
        for(UINT i=0;i<2;++i){
            gray_[i]=jf::Tex(dev,w_/2,h_/2,DXGI_FORMAT_R8_UNORM);
            grayPass_.Bind(dev,i,color_[i].Get(),gray_[i].Get());
            if(observe_){
                grid_[i]=jf::Tex(dev,32,18,DXGI_FORMAT_R32G32_FLOAT);
                readback_[i]=jf::Buf(dev,256*18,D3D12_HEAP_TYPE_READBACK,D3D12_RESOURCE_STATE_COPY_DEST);
                gridPass_.Bind(dev,i,flowHistory_[i].Get(),grid_[i].Get());
            }
        }
        rectBuffer_=jf::Buf(dev,1024,D3D12_HEAP_TYPE_UPLOAD,D3D12_RESOURCE_STATE_GENERIC_READ);
        void* rp{};D3D12_RANGE noRead{0,0};HR(rectBuffer_->Map(0,&noRead,&rp),"JustFlow rectangles map");
        memcpy(rp,jf::rects.data(),1024);rectBuffer_->Unmap(0,nullptr);
        D3D12_DESCRIPTOR_HEAP_DESC hd{};''')
    s=s.replace("2*DlssExperiment::kMaxInputSets*4","2*DlssExperiment::kMaxInputSets*5")
    s=s.replace(")*4*stride_",")*5*stride_")
    s=sub(s,'''            hnd.ptr+=stride_;sd.Format=DXGI_FORMAT_B8G8R8A8_UNORM;dev->CreateShaderResourceView(color_[1-c].Get(),&sd,hnd);
            hnd.ptr+=stride_;sd.Format=DXGI_FORMAT_R16G16_FLOAT;dev->CreateShaderResourceView(flowHistory_[1-c].Get(),&sd,hnd);''',
      '''            hnd.ptr+=stride_;
            D3D12_SHADER_RESOURCE_VIEW_DESC rect{};rect.ViewDimension=D3D12_SRV_DIMENSION_BUFFER;rect.Format=DXGI_FORMAT_R32_SINT;
            rect.Shader4ComponentMapping=D3D12_DEFAULT_SHADER_4_COMPONENT_MAPPING;rect.Buffer.NumElements=256;
            dev->CreateShaderResourceView(rectBuffer_.Get(),&rect,hnd);
            hnd.ptr+=stride_;sd.Format=DXGI_FORMAT_R8_UNORM;dev->CreateShaderResourceView(gray_[c].Get(),&sd,hnd);
            hnd.ptr+=stride_;dev->CreateShaderResourceView(gray_[1-c].Get(),&sd,hnd);''')
    s=sub(s,"cp[1].Constants.Num32BitValues=2;","cp[1].Constants.Num32BitValues=6;")
    # Original expand.hlsl math, adapting only packed CUDA buffer loads.
    conv=r"""
ByteAddressBuffer packedFlow:register(t0);
RWTexture2D<float2> outputFlow:register(u0);
cbuffer Extent:register(b0){uint fw,fh,ofa_w,ofa_h,mw,mh;};
float2 ReadFlow(int2 p){uint x=packedFlow.Load(4*(p.y*fw+p.x));return float2(int(x<<16)>>16,int(x)>>16);}
[numthreads(16,8,1)] void Convert(uint3 id:SV_DispatchThreadID){
 if(id.x>=mw||id.y>=mh)return;
 const int2 limit=int2(fw-1,fh-1);
 const float2 q=(float2(id.xy)+.5)*float2(ofa_w,ofa_h)/float2(mw,mh)/4-.5;
 const int2 a=int2(floor(q));const float2 t=frac(q);
 const int2 c00=clamp(a,0,limit),c10=clamp(a+int2(1,0),0,limit),c01=clamp(a+int2(0,1),0,limit),c11=clamp(a+int2(1,1),0,limit);
 float2 v=lerp(lerp(ReadFlow(c00),ReadFlow(c10),t.x),lerp(ReadFlow(c01),ReadFlow(c11),t.x),t.y);
 v=v/32.*float2(mw,mh)/float2(ofa_w,ofa_h);
 outputFlow[id.xy]=length(v)<.5?float2(0,0):v;
}
"""
    s=re.sub(r'(R"CONVERT\()(.*?)(\)CONVERT";)',lambda m:m[1]+conv+m[3],s,count=1,flags=re.S)
    shader=r"""
Texture2D<float4> src:register(t0);
Texture2D<float2> mv:register(t1);
Buffer<int> rects:register(t2);
Texture2D<float> gcur:register(t3);
Texture2D<float> gprev:register(t4);
SamplerState samp:register(s0);
cbuffer Settings:register(b0){float horizon;float2 motionInv;float nrects;float2 grayInv;float2 srcSize;float4 unused;};
struct V{float4 p:SV_Position;float2 uv:TEXCOORD0;};
V VS(uint id:SV_VertexID){
 V o;float2 p=float2(id==2?3.0:-1.0,id==1?3.0:-1.0);
 o.p=float4(p,0,1);o.uv=float2((p.x+1)*.5,1-(p.y+1)*.5);return o;
}
float StaticWeight(float2 uv,float2 duv){
 const float2 cross[5]={float2(0,0),float2(-1,0),float2(1,0),float2(0,-1),float2(0,1)};
 float e0=0,ef=0;
 [unroll]for(int i=0;i<5;++i){
    const float2 p=uv+cross[i]*grayInv;
    const float c=gcur.SampleLevel(samp,p,0);
    e0+=abs(gprev.SampleLevel(samp,p,0)-c);
    ef+=abs(gprev.SampleLevel(samp,p+duv,0)-c);
 }
 return saturate((.6*ef-e0)/(.4*ef+1e-3));
}
float4 PS(V i):SV_Target{
 const float2 uv=i.uv;
 if(horizon<=0)return src.SampleLevel(samp,uv,0);
 const float2 duv=mv.SampleLevel(samp,uv,0)*motionInv;
 float4 c=src.SampleLevel(samp,saturate(uv+duv*horizon),0);
 const float ws=StaticWeight(uv,duv);
 [branch]if(ws>.001)c=lerp(c,src.SampleLevel(samp,uv,0),ws);
 const float2 p=floor(uv*srcSize);
 [loop]for(uint k=0;k<min((uint)nrects,64u);++k){
   if(p.x>=rects[k*4]&&p.y>=rects[k*4+1]&&p.x<rects[k*4+2]&&p.y<rects[k*4+3])c=src.SampleLevel(samp,uv,0);
 }
 return float4(c.rgb,1);
}
"""
    s=re.sub(r'(R"HLSL\()(.*?)(\)HLSL";)',lambda m:m[1]+shader+m[3],s,count=1,flags=re.S)
    anchor="        list->CopyTextureRegion(&dest,0,0,0,&src,nullptr);\n        Transition(list,dst,D3D12_RESOURCE_STATE_COPY_DEST,D3D12_RESOURCE_STATES(D3D12_RESOURCE_STATE_PIXEL_SHADER_RESOURCE|D3D12_RESOURCE_STATE_NON_PIXEL_SHADER_RESOURCE));"
    s=sub(s,anchor,anchor+'''
        jf::Barrier(list,gray_[index].Get(),jf::Read,D3D12_RESOURCE_STATE_UNORDERED_ACCESS);
        const UINT gc[]={w_,h_,w_/2,h_/2,2,2};
        grayPass_.Run(list,index,gc,w_/2,h_/2);
        jf::Barrier(list,gray_[index].Get(),D3D12_RESOURCE_STATE_UNORDERED_ACCESS,jf::Read);''')
    s=sub(s,'''const UINT extent[]={flowW_,flowH_};
        list->SetComputeRoot32BitConstants(1,2,extent,0);
        list->Dispatch((flowW_+15)/16,(flowH_+7)/8,1);''',
      '''const UINT extent[]={flowW_,flowH_,w_/2,h_/2,w_,h_};
        list->SetComputeRoot32BitConstants(1,6,extent,0);
        list->Dispatch((w_+15)/16,(h_+7)/8,1);''')
    s=sub(s,"        Transition(list,dst,D3D12_RESOURCE_STATE_UNORDERED_ACCESS,kFlowRead);\n    }",
      '''        Transition(list,dst,D3D12_RESOURCE_STATE_UNORDERED_ACCESS,kFlowRead);
        if(observe_){
            auto* grid=grid_[index].Get();jf::Barrier(list,grid,jf::Read,D3D12_RESOURCE_STATE_UNORDERED_ACCESS);
            const UINT ext[]={w_,h_};gridPass_.Run(list,index,ext,32,18);
            jf::Barrier(list,grid,D3D12_RESOURCE_STATE_UNORDERED_ACCESS,D3D12_RESOURCE_STATE_COPY_SOURCE);
            D3D12_TEXTURE_COPY_LOCATION src{};src.pResource=grid;src.Type=D3D12_TEXTURE_COPY_TYPE_SUBRESOURCE_INDEX;
            D3D12_TEXTURE_COPY_LOCATION dst{};dst.pResource=readback_[index].Get();dst.Type=D3D12_TEXTURE_COPY_TYPE_PLACED_FOOTPRINT;
            dst.PlacedFootprint.Footprint={DXGI_FORMAT_R32G32_FLOAT,32,18,1,256};
            list->CopyTextureRegion(&dst,0,0,0,&src,nullptr);
            jf::Barrier(list,grid,D3D12_RESOURCE_STATE_COPY_SOURCE,jf::Read);
        }
    }
    ID3D12Resource* Flow(UINT i)const{return flowHistory_[i].Get();}
    bool Median(UINT i,float& x,float& y){
        if(!observe_)return false;
        float* p{};D3D12_RANGE range{0,256*18};if(FAILED(readback_[i]->Map(0,&range,reinterpret_cast<void**>(&p))))return false;
        float xs[576],ys[576];for(UINT j=0;j<576;++j){xs[j]=p[j*2];ys[j]=p[j*2+1];}
        D3D12_RANGE noWrite{0,0};readback_[i]->Unmap(0,&noWrite);
        std::nth_element(xs,xs+288,xs+576);std::nth_element(ys,ys+288,ys+576);x=xs[288];y=ys[288];return true;
    }''')
    s,n=re.subn(r'float args\[12\]=\{[^;]*\};','float args[12]={horizon,1.f/w_,1.f/h_,float(jf::rectCount),1.f/(w_/2),1.f/(h_/2),float(w_),float(h_),0,0,0,0};',s,count=1)
    assert n==1
    return s
edit("v117_extrapolation.h",warp)

# Rec.709 area-average grayscale replicated in the SDK's ABGR8 plane,
# so CUDA OFA sees exactly the grayscale used by the protection shader.
def luma(s):
    a=s.index(" // Two independent 16-bit lanes for bytes 0 and 2.")
    b=s.index(" mul.wide.u32 %rd6",a)
    l=[]
    for c,shift in enumerate((0,8,16)):
        reg=15+c
        l.append(f" mov.u32 %r{reg},0;")
        for k in (11,12,13,14):
            l.append(f" shr.u32 %r18,%r{k},{shift};")
            l.append(" and.b32 %r18,%r18,255;")
            l.append(f" add.u32 %r{reg},%r{reg},%r18;")
    l+=[" cvt.rn.f32.u32 %f0,%r15;"," cvt.rn.f32.u32 %f1,%r16;"," cvt.rn.f32.u32 %f2,%r17;",
        " mul.f32 %f0,%f0,0.0722;"," fma.rn.f32 %f0,%f1,0.7152,%f0;"," fma.rn.f32 %f0,%f2,0.2126,%f0;",
        " mul.f32 %f0,%f0,0.25;"," cvt.rni.u32.f32 %r15,%f0;"," mul.lo.u32 %r15,%r15,0x00010101;"," or.b32 %r15,%r15,0xff000000;"]
    s=s[:a]+"\n".join(l)+"\n"+s[b:]
    return sub(s," .reg .b64 %rd<12>;"," .reg .b64 %rd<12>;\n .reg .f32 %f<3>;")
edit("nvof_cuda_bridge.cpp",luma)
