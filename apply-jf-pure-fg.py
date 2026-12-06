from pathlib import Path
import re
root=Path("fg/source")
def sub(s,a,b):
    assert s.count(a)==1,"anchor mismatch: "+a[:120]
    return s.replace(a,b,1)
def edit(name,f):
    p=root/name
    p.write_text(f(p.read_text(encoding="utf-8")),encoding="utf-8")

# Match upstream integer-block OFA input sizing for the 960x540 target.
(root/"jf_gray_extent.h").write_text(r'''#pragma once
#include <algorithm>
namespace jf {
inline unsigned BlockW(unsigned w){return std::max(1u,(w+480)/960);}
inline unsigned BlockH(unsigned h){return std::max(1u,(h+270)/540);}
inline unsigned GrayW(unsigned w){return w/BlockW(w);}
inline unsigned GrayH(unsigned h){return h/BlockH(h);}
}
''',encoding="utf-8")

def cuda(s):
    s='#include "jf_gray_extent.h"\n'+s
    s=sub(s,"width_=captureWidth/2;height_=captureHeight/2;",
      "width_=jf::GrayW(captureWidth);height_=jf::GrayH(captureHeight);")
    s=sub(s,"requestedGrid!=4||","requestedGrid!=2||")
    s=sub(s,"init.outGridSize=NV_OF_OUTPUT_VECTOR_GRID_SIZE_4;","init.outGridSize=NV_OF_OUTPUT_VECTOR_GRID_SIZE_2;")
    assert s.count("NV_OF_BUFFER_FORMAT_ABGR8")==3
    s=s.replace("NV_OF_BUFFER_FORMAT_ABGR8","NV_OF_BUFFER_FORMAT_GRAYSCALE8")
    assert s.count("stride.strideInfo[0].strideXInBytes<width_*4")==2
    s=s.replace("stride.strideInfo[0].strideXInBytes<width_*4","stride.strideInfo[0].strideXInBytes<width_")
    s=sub(s,"const size_t rowBytes=size_t(width_)*4;","const size_t rowBytes=size_t(width_);")
    # DirectCaptureInputs is also called for the independent-history route.
    # That route must validate the GRAY8 footprint, not a four-byte color
    # image. NvFBC retains its own maximum-sized native RAW allocations.
    s=sub(s,"!v102::NativeAllocationFits(width_,height_,cudaSourcePitches_[i],base,ptr,bytes)||",
      """ptr<base || uint64_t(ptr-base)>uint64_t(bytes) ||
           cudaSourcePitches_[i]<width_ ||
           (uint64_t(height_-1)*cudaSourcePitches_[i]+width_)>uint64_t(bytes)-uint64_t(ptr-base) ||
           ptr==cudaRawPointers_[0]||ptr==cudaRawPointers_[1]||ptr==cudaRawPointers_[2]||""")
    s=sub(s,'reason=L"All three native CUDA OFA images validated; capture maximum may differ from native OFA pitch/capacity";',
      'reason=L"All three separate R8 CUDA OFA images validated; NvFBC retains its own native RAW allocations";')
    s=sub(s,'reason=L"NvOFA slot "+std::to_wstring(i)+L" capacity/pitch incompatible: NvFBC requires "+',
      'reason=L"Separate GRAY8 OFA slot "+std::to_wstring(i)+L" capacity/pitch incompatible; native NvFBC maximum "+')

    # Driver JIT kernel writes one true R8 luma byte. Integer box sizes
    # follow the upstream rule, including 4:3 sources.
    ptx=r'''
.version 6.4
.target sm_52
.address_size 64
.visible .entry HalfABGR(
 .param .u64 src,.param .u64 dst,.param .u32 sp,.param .u32 dp,
 .param .u32 w,.param .u32 h,.param .u32 bx,.param .u32 by)
{
 .reg .pred %p<5>;
 .reg .b32 %r<32>;
 .reg .b64 %rd<12>;
 .reg .f32 %f<8>;
 ld.param.u64 %rd0,[src];
 ld.param.u64 %rd1,[dst];
 ld.param.u32 %r0,[sp];
 ld.param.u32 %r1,[dp];
 ld.param.u32 %r2,[w];
 ld.param.u32 %r3,[h];
 ld.param.u32 %r4,[bx];
 ld.param.u32 %r5,[by];
 mov.u32 %r6,%ctaid.x;
 mov.u32 %r7,%ntid.x;
 mov.u32 %r8,%tid.x;
 mad.lo.u32 %r9,%r6,%r7,%r8;
 mov.u32 %r6,%ctaid.y;
 mov.u32 %r7,%ntid.y;
 mov.u32 %r8,%tid.y;
 mad.lo.u32 %r10,%r6,%r7,%r8;
 setp.ge.u32 %p0,%r9,%r2;
 setp.ge.u32 %p1,%r10,%r3;
 or.pred %p2,%p0,%p1;
 @%p2 bra DONE;
 mul.lo.u32 %r11,%r9,%r4;
 mul.lo.u32 %r12,%r10,%r5;
 mov.u32 %r13,0;
 mov.f32 %f0,0f00000000;
 YLOOP:
 mov.u32 %r14,0;
 add.u32 %r15,%r12,%r13;
 mul.wide.u32 %rd2,%r15,%r0;
 add.u64 %rd3,%rd0,%rd2;
 XLOOP:
 add.u32 %r16,%r11,%r14;
 mul.wide.u32 %rd4,%r16,4;
 add.u64 %rd5,%rd3,%rd4;
 ld.global.u32 %r17,[%rd5];
 and.b32 %r18,%r17,255;
 shr.u32 %r19,%r17,8;
 and.b32 %r19,%r19,255;
 shr.u32 %r20,%r17,16;
 and.b32 %r20,%r20,255;
 cvt.rn.f32.u32 %f1,%r18;
 cvt.rn.f32.u32 %f2,%r19;
 cvt.rn.f32.u32 %f3,%r20;
 mul.f32 %f1,%f1,0.0722;
 fma.rn.f32 %f1,%f2,0.7152,%f1;
 fma.rn.f32 %f1,%f3,0.2126,%f1;
 add.f32 %f0,%f0,%f1;
 add.u32 %r14,%r14,1;
 setp.lt.u32 %p3,%r14,%r4;
 @%p3 bra XLOOP;
 add.u32 %r13,%r13,1;
 setp.lt.u32 %p4,%r13,%r5;
 @%p4 bra YLOOP;
 mul.lo.u32 %r21,%r4,%r5;
 cvt.rn.f32.u32 %f4,%r21;
 div.rn.f32 %f0,%f0,%f4;
 cvt.rni.u32.f32 %r22,%f0;
 mul.wide.u32 %rd6,%r10,%r1;
 cvt.u64.u32 %rd7,%r9;
 add.u64 %rd8,%rd1,%rd6;
 add.u64 %rd8,%rd8,%rd7;
 st.global.u8 [%rd8],%r22;
 DONE: ret;
}
'''
    s,n=re.subn(r'(static const char halfPtx\[\]=R"PTX\()(.*?)(\)PTX";)',lambda m:m[1]+ptx+m[3],s,count=1,flags=re.S)
    assert n==1
    s=sub(s,"void* args[]={&src,&dst,&sp,&dp,&hw,&hh};",
      "UINT bx=jf::BlockW(captureWidth_),by=jf::BlockH(captureHeight_);\n    void* args[]={&src,&dst,&sp,&dp,&hw,&hh,&bx,&by};")
    s=s.replace("50% width and height, 4x4 FAST cost OFF","JustFlow grayscale input, 2x2 FAST cost OFF")
    return s
edit("nvof_cuda_bridge.cpp",cuda)

def bridge(s):
    s='#include "jf_gray_extent.h"\n'+s
    s=sub(s,'if (nvofGrid!=4) throw std::runtime_error("FG requires NvOFA 4x4 FAST.");',
      'if (nvofGrid!=2) throw std::runtime_error("JustFlow FG requires NvOFA 2x2 FAST.");')
    s=sub(s,"rw=(UINT(capture.Width)/2+nvofGrid-1)/nvofGrid;rh=(UINT(capture.Height)/2+nvofGrid-1)/nvofGrid;",
      "rw=(jf::GrayW(UINT(capture.Width))+nvofGrid-1)/nvofGrid;rh=(jf::GrayH(capture.Height)+nvofGrid-1)/nvofGrid;")
    return s
edit("dlss_bridge.cpp",bridge)

def extent(s):
    s='#include "jf_gray_extent.h"\n'+s
    s=sub(s,"jf::Tex(dev,w_/2,h_/2,DXGI_FORMAT_R8_UNORM)","jf::Tex(dev,jf::GrayW(w_),jf::GrayH(h_),DXGI_FORMAT_R8_UNORM)")
    s=sub(s,"const UINT gc[]={w_,h_,w_/2,h_/2,2,2};","const UINT gc[]={w_,h_,jf::GrayW(w_),jf::GrayH(h_),jf::BlockW(w_),jf::BlockH(h_)};")
    s=sub(s,"grayPass_.Run(list,index,gc,w_/2,h_/2);","grayPass_.Run(list,index,gc,jf::GrayW(w_),jf::GrayH(h_));")
    s=sub(s,"const UINT extent[]={flowW_,flowH_,w_/2,h_/2,w_,h_};","const UINT extent[]={flowW_,flowH_,jf::GrayW(w_),jf::GrayH(h_),w_,h_};")
    s=sub(s,"/float2(mw,mh)/4-.5;","/float2(mw,mh)/2-.5;")
    return s
edit("v117_extrapolation.h",extent)

# Upstream JustFlow shader, with buffer binding adaptation and optional native core.
upstream=Path("fg/justflow-original/warp.hlsl").read_text(encoding="utf-8")
compute=sub(upstream,"Texture2D<int>      rects","Buffer<int>         rects")
compute=re.sub(r"rects\[uint2\((.*?), 0\)\]",r"rects[\1]",compute)
compute=sub(compute,"uint nrects, gw, gh; };","uint nrects, gw, gh; float radius, feather; float2 outputSize; };")
compute=sub(compute,"    const float2 duv = mv.SampleLevel",'''    // Native core exits before flow sampling or extrapolation.
    const float distancePx = length((uv - 0.5) * outputSize);
    [branch] if (radius > 0 && distancePx <= radius)
    {
        dst[id.xy] = float4(src[id.xy].rgb, 1);
        return;
    }
    const float2 duv = mv.SampleLevel''')
compute=sub(compute,"    dst[id.xy] = float4(c.rgb, 1);",'''    [branch] if (radius > 0 && feather > 0 && distancePx < radius + feather)
        c = lerp(src[id.xy], c, smoothstep(radius, radius + feather, distancePx));
    dst[id.xy] = float4(c.rgb, 1);''')
Path("fg/justflow-original/warp-native-center.hlsl").write_text(compute,encoding="utf-8")

def warp(s):
    s=sub(s,"ComPtr<ID3D12PipelineState> pso_,fastPSO_;","ComPtr<ID3D12PipelineState> pso_,warpCompute_;")
    s=sub(s,"ComPtr<ID3D12DescriptorHeap> heap_;","ComPtr<ID3D12DescriptorHeap> heap_,blitHeap_;\n    ComPtr<ID3D12Resource> computed_;\n    ComPtr<ID3D12RootSignature> warpRoot_;")
    s=sub(s,'        HR(dev->CreateRootSignature(0,blob->GetBufferPointer(),blob->GetBufferSize(),IID_PPV_ARGS(&pureRoot_)),"V119 root");',
'''        D3D12_DESCRIPTOR_RANGE warpRanges[2]={range,{}};
        warpRanges[1].RangeType=D3D12_DESCRIPTOR_RANGE_TYPE_UAV;
        warpRanges[1].NumDescriptors=1;
        warpRanges[1].OffsetInDescriptorsFromTableStart=5;
        params[0].DescriptorTable={2,warpRanges};
        rs.Flags=D3D12_ROOT_SIGNATURE_FLAG_NONE;
        blob.Reset();rsError.Reset();
        HR(D3D12SerializeRootSignature(&rs,D3D_ROOT_SIGNATURE_VERSION_1,&blob,&rsError),"JustFlow compute root serialize");
        HR(dev->CreateRootSignature(0,blob->GetBufferPointer(),blob->GetBufferSize(),IID_PPV_ARGS(&warpRoot_)),"JustFlow compute root");
        range.NumDescriptors=2;
        params[0].DescriptorTable={1,&range};
        rs.Flags=D3D12_ROOT_SIGNATURE_FLAG_ALLOW_INPUT_ASSEMBLER_INPUT_LAYOUT;
        blob.Reset();rsError.Reset();
        HR(D3D12SerializeRootSignature(&rs,D3D_ROOT_SIGNATURE_VERSION_1,&blob,&rsError),"JustFlow blit root serialize");
        HR(dev->CreateRootSignature(0,blob->GetBufferPointer(),blob->GetBufferSize(),IID_PPV_ARGS(&pureRoot_)),"JustFlow blit root");''')
    s=sub(s,"hd.NumDescriptors=2*DlssExperiment::kMaxInputSets*5;","hd.NumDescriptors=2*DlssExperiment::kMaxInputSets*6;")
    s=sub(s,"hnd.ptr+=(c*DlssExperiment::kMaxInputSets+s)*5*stride_;","hnd.ptr+=(c*DlssExperiment::kMaxInputSets+s)*6*stride_;")
    s=sub(s,"        for(UINT c=0;c<2;++c) for(UINT s=0;s<DlssExperiment::kMaxInputSets;++s) {",
'''        computed_=jf::Tex(dev,w_,h_,DXGI_FORMAT_R8G8B8A8_UNORM);
        for(UINT c=0;c<2;++c) for(UINT s=0;s<DlssExperiment::kMaxInputSets;++s) {''')
    s=sub(s,"            hnd.ptr+=stride_;dev->CreateShaderResourceView(gray_[1-c].Get(),&sd,hnd);\n        }",
'''            hnd.ptr+=stride_;dev->CreateShaderResourceView(gray_[1-c].Get(),&sd,hnd);
            hnd.ptr+=stride_;jf::Uav(dev,computed_.Get(),hnd);
        }
        hd.NumDescriptors=4;
        HR(dev->CreateDescriptorHeap(&hd,IID_PPV_ARGS(&blitHeap_)),"JustFlow presentation descriptors");
        for(UINT c=0;c<2;++c){
            auto hnd=blitHeap_->GetCPUDescriptorHandleForHeapStart();hnd.ptr+=c*2*stride_;
            jf::Srv(dev,computed_.Get(),hnd);hnd.ptr+=stride_;jf::Srv(dev,color_[c].Get(),hnd);
        }''')
    blit=r"""
Texture2D<float4> generated:register(t0);
Texture2D<float4> nativeFrame:register(t1);
SamplerState samp:register(s0);
cbuffer C:register(b0){uint w,h,ww,wh;float t;uint nrects,gw,gh;float radius,feather;float2 outputSize;};
struct V{float4 p:SV_Position;float2 uv:TEXCOORD0;};
V VS(uint id:SV_VertexID){
 V o;float2 p=float2(id==2?3.0:-1.0,id==1?3.0:-1.0);
 o.p=float4(p,0,1);o.uv=float2((p.x+1)*.5,1-(p.y+1)*.5);return o;
}
float4 PS(V i):SV_Target{
 // Guarantee no generated bilinear sample bleeds into the output circle.
 [branch] if(radius>0 && length((i.uv-.5)*outputSize)<=radius)
    return float4(nativeFrame.SampleLevel(samp,i.uv,0).rgb,1);
 return generated.SampleLevel(samp,i.uv,0);
}
"""
    s,n=re.subn(r'(R"HLSL\()(.*?)(\)HLSL";)',lambda m:m[1]+blit+m[3],s,count=1,flags=re.S)
    assert n==1
    s=sub(s,"        ComPtr<ID3DBlob> vs,ps,err;",'''        static constexpr char warpShader[]=R"JFCOMPUTE('''+compute+''')JFCOMPUTE";
        ComPtr<ID3DBlob> warpCode,warpError;
        const HRESULT warpHr=D3DCompile(warpShader,sizeof(warpShader)-1,nullptr,nullptr,nullptr,"CSMain","cs_5_0",D3DCOMPILE_OPTIMIZATION_LEVEL3,0,&warpCode,&warpError);
        if(FAILED(warpHr))throw std::runtime_error(std::string("JustFlow compute shader: ")+(warpError?static_cast<const char*>(warpError->GetBufferPointer()):"compile failed"));
        D3D12_COMPUTE_PIPELINE_STATE_DESC warpDesc{};
        warpDesc.pRootSignature=warpRoot_.Get();
        warpDesc.CS={warpCode->GetBufferPointer(),warpCode->GetBufferSize()};
        HR(dev->CreateComputePipelineState(&warpDesc,IID_PPV_ARGS(&warpCompute_)),"JustFlow upstream compute PSO");
        ComPtr<ID3DBlob> vs,ps,err;''')
    a=s.index("        vs.Reset();ps.Reset();")
    b=s.index("\n    }",a)
    s=s[:a]+s[b:]
    a=s.index("        Transition(list,back,D3D12_RESOURCE_STATE_PRESENT,D3D12_RESOURCE_STATE_RENDER_TARGET);",s.index("    void Draw("))
    b=s.index("        D3D12_VIEWPORT vp",a)
    s=s[:a]+'''        struct Constants{UINT w,h,ww,wh;float t;UINT nrects,gw,gh;float radius,feather,outW,outH;};
        static_assert(sizeof(Constants)==48);
        const Constants args{w_,h_,w_,h_,horizon,jf::rectCount,jf::GrayW(w_),jf::GrayH(h_),float(jf::centerRadius),float(jf::centerFeather),float(outW),float(outH)};
        jf::Barrier(list,computed_.Get(),jf::Read,D3D12_RESOURCE_STATE_UNORDERED_ACCESS);
        list->SetPipelineState(warpCompute_.Get());list->SetComputeRootSignature(warpRoot_.Get());
        ID3D12DescriptorHeap* heaps[]={heap_.Get()};list->SetDescriptorHeaps(1,heaps);
        auto handle=heap_->GetGPUDescriptorHandleForHeapStart();handle.ptr+=(color*DlssExperiment::kMaxInputSets+set)*6*stride_;
        list->SetComputeRootDescriptorTable(0,handle);
        list->SetComputeRoot32BitConstants(1,12,&args,0);
        list->Dispatch((w_+7)/8,(h_+7)/8,1);
        jf::Barrier(list,computed_.Get(),D3D12_RESOURCE_STATE_UNORDERED_ACCESS,jf::Read);
        Transition(list,back,D3D12_RESOURCE_STATE_PRESENT,D3D12_RESOURCE_STATE_RENDER_TARGET);
        list->SetPipelineState(pso_.Get());list->SetGraphicsRootSignature(pureRoot_.Get());
        heaps[0]=blitHeap_.Get();list->SetDescriptorHeaps(1,heaps);
        handle=blitHeap_->GetGPUDescriptorHandleForHeapStart();handle.ptr+=color*2*stride_;
        list->SetGraphicsRootDescriptorTable(0,handle);
        list->SetGraphicsRoot32BitConstants(1,12,&args,0);
'''+s[b:]
    return s
edit("v117_extrapolation.h",warp)



def main(s):
    s='#include "jf_gray_extent.h"\n'+s
    s=sub(s,"UINT nvofGrid_{4};","UINT nvofGrid_{2};")
    s=sub(s,"warp=0,grid=4;","warp=0,grid=2;")
    s=sub(s,"warp>1 || grid!=4","warp>1 || grid!=2")
    s=sub(s,"nvofGrid_=4; // Turing: 4x4 FAST only.","nvofGrid_=2; // JustFlow default on the RTX 5060 Ti.")
    s=sub(s,'+L" 4 "+engineStopEventName_;','+L" 2 "+engineStopEventName_;')
    s=sub(s,"gDLSS.MotionAnalysisWidth()!=width/2 || gDLSS.MotionAnalysisHeight()!=height/2",
      "gDLSS.MotionAnalysisWidth()!=jf::GrayW(width) || gDLSS.MotionAnalysisHeight()!=jf::GrayH(height)")
    s=s.replace("JustFlow Half4: CUDA NvOFA input was not 50% width and height; no fallback.",
      "JustFlow: unexpected grayscale input extent; no fallback.")
    s=s.replace("4x4 FAST","2x2 FAST").replace("50% OFA input only; native output.","JustFlow grayscale OFA extent; native output.")
    # Match upstream evenly spaced (i+1)/multiplier fractions. The existing
    # dynamic target, no-backlog admission and long-gap safety remain extensions.
    s=sub(s,"alpha=std::clamp(float(bounded)/float(delta),0.0f,0.95f);",
      """const float fraction=float(synthetic+1)/float(generatedLimit+1);
                            alpha=std::min(fraction,float(v133::SafeMotionWindow(delta,freq))/float(delta));""")
    return s
edit("main.cpp",main)
Path("fg/tests/jf_gray_extent.cpp").write_text(r'''#include "../source/jf_gray_extent.h"
#include <cassert>
int main(){
 assert(jf::GrayW(1920)==960 && jf::GrayH(1080)==540);
 assert(jf::GrayW(1280)==1280 && jf::GrayH(960)==480);
 assert(jf::GrayW(1440)==720 && jf::GrayH(1080)==540);
 assert(jf::GrayW(2560)==853 && jf::GrayH(1440)==480);
}
''',encoding="utf-8")
print("JustFlow compute generation, original gray extent and even fractions; stable LateWarp unchanged.")
