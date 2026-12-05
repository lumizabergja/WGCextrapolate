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


def late(s):
    s=sub(s,'#include "justflow-native-latewarp.h"','#include "justflow-native-latewarp.h"\n#include "jf_original.h"')
    s=sub(s,"JfNativeLatewarp native_;","JfNativeLatewarp native_;jf::Compute maskPass_;UINT workW_{},workH_{},maskW_{},maskH_{};")
    # No custom HUD/weapon/center mask or extra color blending.
    shader=r"""
Texture2D<float4> nativeWarp:register(t5);
SamplerState bilinear:register(s0);
struct V {float4 p:SV_Position;float2 uv:TEXCOORD0;};
V VS(uint id:SV_VertexID){V o;float2 uv=float2((id<<1)&2,id&2);o.p=float4(uv*float2(2,-2)+float2(-1,1),0,1);o.uv=uv;return o;}
float4 PSNative(V i):SV_Target{return nativeWarp.SampleLevel(bilinear,i.uv,0);}
"""
    s,n=re.subn(r'(R"V130\()(.*?)(\)V130";)',lambda m:m[1]+shader+m[3],s,count=1,flags=re.S)
    assert n==1
    s=sub(s,"bool nativeMask,ID3D12CommandQueue* queue) {","bool nativeMask,ID3D12CommandQueue* queue,ID3D12Resource* flow0,ID3D12Resource* flow1) {")
    s=sub(s,"native_.Init(dev,queue,w_,h_,std::max(1u,w_/8),std::max(1u,h_/8));",
      '''workW_=UINT(flow0->GetDesc().Width);workH_=flow0->GetDesc().Height;
        maskW_=(workW_+3)/4;maskH_=(workH_+3)/4;
        native_.Init(dev,queue,w_,h_,workW_,workH_);''')
    start=s.index("        auto md=colorDesc;")
    end=s.index("        D3D12_DESCRIPTOR_HEAP_DESC sh{}",start)
    s=s[:start]+'''        maskPass_.Init(dev,jf::nowarpShader,6,2);
        for(UINT i=0;i<2;++i){
            mask_[i]=jf::Tex(dev,maskW_,maskH_,DXGI_FORMAT_R8_UNORM,Read);
            maskPass_.Bind(dev,i,i?flow1:flow0,mask_[i].Get());
        }
'''+s[end:]
    s=sub(s,"        for(UINT i=0;i<2;++i){dev->CreateRenderTargetView(mask_[i].Get(),nullptr,MaskRtv(i));}","")
    s=sub(s,'pso("PSWarp",desc.Format,warp_);pso("PSMask",md.Format,maskPso_);pso("PSNative",desc.Format,nativeComposite_);','pso("PSNative",desc.Format,nativeComposite_);')
    start=s.index("        if(real){if(!haveReal_)")
    end=s.index('        HR(l->Close(),"V130 final close")',start)
    s=s[:start]+'''        if(real)haveReal_=true;
        auto* input=cacheIsReal_?real_[index_].Get():cache_.Get();
        // JustFlow bypasses NGX until its learned model has reliable movement.
        if(p.dx==0.f && p.dy==0.f) {
            if(!real){
                Barrier(l,input,Read,D3D12_RESOURCE_STATE_COPY_SOURCE);
                Barrier(l,back,D3D12_RESOURCE_STATE_PRESENT,D3D12_RESOURCE_STATE_COPY_DEST);
                l->CopyResource(back,input);
                Barrier(l,back,D3D12_RESOURCE_STATE_COPY_DEST,D3D12_RESOURCE_STATE_PRESENT);
                Barrier(l,input,D3D12_RESOURCE_STATE_COPY_SOURCE,Read);
            }
        }else{
            ID3D12Resource* mask=nullptr;
            const auto npsr=D3D12_RESOURCE_STATE_NON_PIXEL_SHADER_RESOURCE;
            if(p.historyValid>0.5f){
                UINT flowIndex=UINT(p.keyR);
                mask=mask_[flowIndex].Get();
                struct {UINT ww,wh,mw,mh;float gx,gy;} constants{workW_,workH_,maskW_,maskH_,p.historyX,p.historyY};
                Barrier(l,mask,Read,D3D12_RESOURCE_STATE_UNORDERED_ACCESS);
                maskPass_.Run(l,flowIndex,&constants,maskW_,maskH_);
                Barrier(l,mask,D3D12_RESOURCE_STATE_UNORDERED_ACCESS,npsr);
            }
            Barrier(l,input,Read,npsr);
            native_.Evaluate(l,input,mask,p.dx,p.dy,p.tanX,p.tanY);
            if(mask)Barrier(l,mask,npsr,Read);
            Barrier(l,input,npsr,Read);
            Barrier(l,native_.Output(),D3D12_RESOURCE_STATE_UNORDERED_ACCESS,Read);
            Barrier(l,back,D3D12_RESOURCE_STATE_PRESENT,D3D12_RESOURCE_STATE_RENDER_TARGET);
            draw(nativeComposite_.Get(),(cacheIsReal_?4:0)+index_,target);
            Barrier(l,back,D3D12_RESOURCE_STATE_RENDER_TARGET,D3D12_RESOURCE_STATE_PRESENT);
            Barrier(l,native_.Output(),Read,D3D12_RESOURCE_STATE_UNORDERED_ACCESS);
            // Same UI rectangles as Warp, restored by a direct copy as in
            // JustFlow CopyRects. Coordinates are source pixels.
            if(jf::rectCount){
                Barrier(l,input,Read,D3D12_RESOURCE_STATE_COPY_SOURCE);
                Barrier(l,back,D3D12_RESOURCE_STATE_PRESENT,D3D12_RESOURCE_STATE_COPY_DEST);
                D3D12_TEXTURE_COPY_LOCATION src{},dst{};src.pResource=input;dst.pResource=back;
                src.Type=dst.Type=D3D12_TEXTURE_COPY_TYPE_SUBRESOURCE_INDEX;
                for(UINT i=0;i<jf::rectCount;++i){
                    auto scale=[](int p,UINT srcExtent,UINT dstExtent){
                        return UINT(std::clamp(double(p)*dstExtent/srcExtent,0.,double(dstExtent)));
                    };
                    const UINT x=scale(jf::rects[i*4],workW_,w_),y=scale(jf::rects[i*4+1],workH_,h_);
                    const UINT x1=scale(jf::rects[i*4+2],workW_,w_),y1=scale(jf::rects[i*4+3],workH_,h_);
                    if(x<x1&&y<y1){D3D12_BOX box{x,y,0,x1,y1,1};l->CopyTextureRegion(&dst,x,y,0,&src,&box);}
                }
                Barrier(l,back,D3D12_RESOURCE_STATE_COPY_DEST,D3D12_RESOURCE_STATE_PRESENT);
                Barrier(l,input,D3D12_RESOURCE_STATE_COPY_SOURCE,Read);
            }
        }
'''+s[end:]
    return s
edit("v130_protected_warp.h",late)

def native(s):
    s=sub(s,'Rect("Latewarp.NoWarpMask",w_,h_);','if(mask){auto md=mask->GetDesc();Rect("Latewarp.NoWarpMask",UINT(md.Width),md.Height);}')
    return s
edit("justflow-native-latewarp.h",native)

def main(s):
    s=sub(s,'#include "v130_protected_warp.h"','#include "v130_protected_warp.h"\n#include "jf_mouse.h"')
    s=sub(s,'const auto mouseIni=appDir/L"FrameWarp.ini";','const auto mouseIni=appDir/L"FrameWarp.ini";\n    jf::LoadRects(mouseIni);')
    s=sub(s,'if(v130WarpEnabled_ || (frameWarpEnabled_ && gDedicatedMouseThread) || v118Mouse) {',
      'if(v130WarpEnabled_){MouseStart();} else if((frameWarpEnabled_ && gDedicatedMouseThread) || v118Mouse) {')
    s=sub(s,'void App::Stop() {','void App::Stop() {\n    MouseStop();')
    s=sub(s,'gDLSS.CompactFlowResource(0),gDLSS.CompactFlowWidth(),gDLSS.CompactFlowHeight());',
      'gDLSS.CompactFlowResource(0),gDLSS.CompactFlowWidth(),gDLSS.CompactFlowHeight(),v130WarpEnabled_);')
    s=sub(s,'d.v130Warp.Init(d.device.Get(),d.backBuffers[0].Get(),true,d.queue.Get());',
      'd.v130Warp.Init(d.device.Get(),d.backBuffers[0].Get(),true,d.queue.Get(),d.extrapolator.Flow(0),d.extrapolator.Flow(1));')
    s=sub(s,"LONGLONG v130Anchor=0,v130Previous=0;",
      '''LONGLONG v130Anchor=0,v130Previous=0;
            UINT64 jfObserved[2]{};
            LONGLONG jfT0[2]{},jfT1[2]{};
            float jfMedianX[2]{},jfMedianY[2]{};
            bool jfValid[2]{};
            auto jfPoll=[&](){
                if(!v130WarpEnabled_)return;
                for(UINT i=0;i<2;++i){
                    if(!motionReady[i] || jfObserved[i]==motionReady[i] || d.v120HistoryFence->GetCompletedValue()<motionReady[i])continue;
                    jfObserved[i]=motionReady[i];
                    jfValid[i]=jfT0[i]>0 && jfT1[i]>jfT0[i] && d.extrapolator.Median(i,jfMedianX[i],jfMedianY[i]);
                    if(jfValid[i])MouseObserve(jfT0[i],jfT1[i],
                        -jfMedianX[i]*float(d.width)/d.sourceWidth,
                        -jfMedianY[i]*float(d.height)/d.sourceHeight);
                }
            };''')
    s=sub(s,"                collectMotion();\n                if(paused_","                collectMotion();jfPoll();\n                if(paused_")
    s=sub(s,"v130CacheAlpha=0;if(v132Native_)v124::ResetCameraHistory();",
      "v130CacheAlpha=0;jfValid[0]=jfValid[1]=false;jfT0[0]=jfT0[1]=jfT1[0]=jfT1[1]=0;MouseReset();if(v132Native_)v124::ResetCameraHistory();")
    s=sub(s,"motionReady[color]=++d.v120HistorySerial;",
      "motionReady[color]=++d.v120HistorySerial;jfT0[color]=previousTime;jfT1[color]=latestTime;jfValid[color]=false;")
    a=s.index("                    if(real){v130Previous=v130Anchor;")
    b=s.index("                    if(v132Native_){",a)
    s=s[:a]+'''                    jfPoll();
                    if(real)v130CacheAlpha=0.f;else if(!reuseWarp)v130CacheAlpha=v130SpecAlpha;
                    // Most recent completed real-pair flow; never stall a real frame for OFA.
                    int jfFlow=-1;
                    for(int k=0;k<2;++k)if(jfValid[k] && jfObserved[k]==motionReady[k] &&
                        (jfFlow<0 || jfT1[k]>jfT1[jfFlow]))jfFlow=k;
                    LARGE_INTEGER lateNow{};QueryPerformanceCounter(&lateNow);
                    float sx=0.f,sy=0.f;
                    bool learned=MousePredict(latestTime,lateNow.QuadPart,sx,sy);
                    if(!real && jfFlow>=0 && jfT1[jfFlow]==latestTime){
                        // Extrapolation already contains the previous interval's camera flow.
                        sx+=v130CacheAlpha*jfMedianX[jfFlow]*float(d.width)/d.sourceWidth;
                        sy+=v130CacheAlpha*jfMedianY[jfFlow]*float(d.height)/d.sourceHeight;
                    }
                    const bool doWarp=learned && fabsf(sx)+fabsf(sy)>=.25f;
                    const float focal=float(d.height)*.5f/tanf(60.f*.00872664626f);
                    const float ty=tanf(60.f*.00872664626f),tx=ty*float(d.width)/d.height;
                    V130ProtectedWarp::Params wp{
                        doWarp?atanf(-sx/focal):0.f,doWarp?atanf(-sy/focal):0.f,
                        jfFlow>=0?jfMedianX[jfFlow]:0.f,jfFlow>=0?jfMedianY[jfFlow]:0.f,
                        tx,ty,jfFlow>=0?1.f:0.f,real?0.f:1.f,
                        1.f/d.width,1.f/d.height,0.f,0.f,
                        float(std::max(0,jfFlow)),0.f,0.f,0.f};
                    const float hx=0.f,hy=0.f;
'''+s[b:]
    s=sub(s,"                    lastGpuDone=warpDone;","                    lastGpuDone=warpDone;\n                    if(doWarp && jfFlow>=0)historyReadDone[jfFlow]=warpDone;")
    return s
edit("main.cpp",main)
p=Path("fg/build-v64.cmd")
s=p.read_text(encoding="utf-8")
p.write_text(sub(s,"main.cpp dlss_bridge.cpp","main.cpp jf_mouse.cpp dlss_bridge.cpp"),encoding="utf-8")
# A documented manual rect list, matching upstream coordinate convention.
p=Path("fg/FrameWarp.ini")
s=p.read_text(encoding="utf-8")
if "[ui]" not in s.lower():
    s+="\n[ui]\n; JustFlow manual UI protection: rect1=x0,y0,x1,y1 in native capture pixels.\n; rect1=0,0,100,100\n"
p.write_text(s,encoding="utf-8")
print("JustFlow original protection port applied; no custom HUD priors or mouse calibration.")
