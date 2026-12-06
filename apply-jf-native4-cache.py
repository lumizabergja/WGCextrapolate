from pathlib import Path
import re
root=Path("fg/source")
def sub(s,a,b):
    assert s.count(a)==1,"native4 anchor mismatch: "+a[:160]
    return s.replace(a,b,1)
def edit(name,f):
    p=root/name;p.write_text(f(p.read_text(encoding="utf-8")),encoding="utf-8")

# Full captured dimensions. No area reduction, not even on 4:3.
edit("jf_gray_extent.h",lambda s:sub(sub(s,
 "return std::max(1u,(w+480)/960);","return 1u;"),
 "return std::max(1u,(h+270)/540);","return 1u;"))

def cuda(s):
    s=sub(s,"requestedGrid!=2||","requestedGrid!=4||")
    s=sub(s,"init.outGridSize=NV_OF_OUTPUT_VECTOR_GRID_SIZE_2;","init.outGridSize=NV_OF_OUTPUT_VECTOR_GRID_SIZE_4;")
    s=s.replace("JustFlow grayscale input, 2x2 FAST cost OFF","native GRAY8, 4x4 FAST cost OFF")
    # Replace the general integer box loop with one pixel load and exact
    # native Rec.709 luma conversion. Retain the existing CUDA arguments
    # and all input/output ownership and fencing.
    a=s.index(" mul.lo.u32 %r11,%r9,%r4;")
    b=s.index(" mul.wide.u32 %rd6,%r10,%r1;",a)
    s=s[:a]+''' mul.wide.u32 %rd2,%r10,%r0;
 add.u64 %rd3,%rd0,%rd2;
 mul.wide.u32 %rd4,%r9,4;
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
 cvt.rni.u32.f32 %r22,%f1;
'''+s[b:]
    return s
edit("nvof_cuda_bridge.cpp",cuda)
edit("dlss_bridge.cpp",lambda s:sub(s,
 'if (nvofGrid!=2) throw std::runtime_error("JustFlow FG requires NvOFA 2x2 FAST.");',
 'if (nvofGrid!=4) throw std::runtime_error("JustFlow FG requires native NvOFA 4x4 FAST.");'))

# D3D12 uses its own native grayscale texture for the original protection
# hypothesis. The CUDA API-owned OFA allocation is not directly shareable
# as a D3D12 texture. Specialize this copy's kernel too, rather than
# introducing another cross-API transfer or weakening resource fences.
def gray(s):
    a=s.index('inline constexpr char grayShader[]=R"JFHLSL(')
    b=s.index(')JFHLSL";',a)
    return s[:a]+'''inline constexpr char grayShader[]=R"JFHLSL(
Texture2D<float4> src:register(t0);
RWTexture2D<float> dst:register(u0);
cbuffer C:register(b0){uint w,h,gw,gh,bw,bh;};
[numthreads(8,8,1)]
void CSMain(uint3 id:SV_DispatchThreadID){
 if(id.x>=gw||id.y>=gh)return;
 dst[id.xy]=dot(src[id.xy].rgb,float3(0.2126,0.7152,0.0722));
}
'''+s[b:]
edit("jf_original.h",gray)

# Cache the original StaticWeight calculation on the FIRST generated
# dispatch of each flow generation. No extra compute pass, no additional
# frame buffering; R32_FLOAT preserves the original float weight.
# Two immutable table variants bind the cache as UAV or SRV, never both.
def shader(s):
    s=sub(s,"RWTexture2D<float4> dst   : register(u0);",
       """RWTexture2D<float4> dst   : register(u0);
Texture2D<float> cachedWeight : register(t5);
RWTexture2D<float> weightOut : register(u1);""")
    s=sub(s,"float2 outputSize; };","float2 outputSize; uint reuseWeights; };")
    s=sub(s,"    const float ws = StaticWeight(uv, duv);",
      """    float ws;
    [branch] if(reuseWeights!=0) ws=cachedWeight.Load(int3(id.xy,0));
    else {
        ws=StaticWeight(uv,duv);
        weightOut[id.xy]=ws;
    }""")
    return s
p=Path("fg/justflow-original/warp-native-center.hlsl")
s=shader(p.read_text(encoding="utf-8"))
p.write_text(s,encoding="utf-8")

def extrap(s):
    s=sub(s,"/float2(mw,mh)/2-.5;","/float2(mw,mh)/4-.5;")
    s=sub(s,"ComPtr<ID3D12Resource> computed_;","ComPtr<ID3D12Resource> computed_,weight_[2];")
    s=sub(s,"range.NumDescriptors=5;","range.NumDescriptors=6;")
    s=sub(s,"params[1].Constants.Num32BitValues=12;","params[1].Constants.Num32BitValues=13;")
    s=sub(s,"warpRanges[1].NumDescriptors=1;","warpRanges[1].NumDescriptors=2;")
    s=sub(s,"warpRanges[1].OffsetInDescriptorsFromTableStart=5;","warpRanges[1].OffsetInDescriptorsFromTableStart=6;")
    s=sub(s,"hd.NumDescriptors=2*DlssExperiment::kMaxInputSets*6;","hd.NumDescriptors=2*DlssExperiment::kMaxInputSets*2*8;")
    s=sub(s,"        for(UINT c=0;c<2;++c) for(UINT s=0;s<DlssExperiment::kMaxInputSets;++s) {",
      """        for(auto& weight:weight_)weight=jf::Tex(dev,w_,h_,DXGI_FORMAT_R32_FLOAT);
        for(UINT c=0;c<2;++c) for(UINT s=0;s<DlssExperiment::kMaxInputSets;++s) for(UINT mode=0;mode<2;++mode) {""")
    s=sub(s,"hnd.ptr+=(c*DlssExperiment::kMaxInputSets+s)*6*stride_;",
       "hnd.ptr+=((c*DlssExperiment::kMaxInputSets+s)*2+mode)*8*stride_;")
    s=sub(s,"            hnd.ptr+=stride_;jf::Uav(dev,computed_.Get(),hnd);",
      """            hnd.ptr+=stride_;sd.Format=DXGI_FORMAT_R32_FLOAT;
            dev->CreateShaderResourceView(mode?weight_[c].Get():nullptr,&sd,hnd);
            hnd.ptr+=stride_;jf::Uav(dev,computed_.Get(),hnd);
            hnd.ptr+=stride_;
            D3D12_UNORDERED_ACCESS_VIEW_DESC wu{};wu.ViewDimension=D3D12_UAV_DIMENSION_TEXTURE2D;wu.Format=DXGI_FORMAT_R32_FLOAT;
            dev->CreateUnorderedAccessView(mode?nullptr:weight_[c].Get(),nullptr,&wu,hnd);""")
    a=s.index('R"JFCOMPUTE(')+len('R"JFCOMPUTE(')
    b=s.index(')JFCOMPUTE";',a)
    s=s[:a]+shader(s[a:b])+s[b:]
    s=sub(s,"float priorScale,bool fastMode=false) {","float priorScale,bool fastMode=false,bool reuseWeights=false) {")
    s=sub(s,"float radius,feather,outW,outH;};","float radius,feather,outW,outH;UINT reuseWeights;};")
    s=sub(s,"static_assert(sizeof(Constants)==48);","static_assert(sizeof(Constants)==52);")
    s=sub(s,"float(jf::centerFeather),float(outW),float(outH)};",
      "float(jf::centerFeather),float(outW),float(outH),reuseWeights?1u:0u};")
    s=sub(s,"        jf::Barrier(list,computed_.Get(),jf::Read,D3D12_RESOURCE_STATE_UNORDERED_ACCESS);",
      """        if(!reuseWeights)jf::Barrier(list,weight_[color].Get(),jf::Read,D3D12_RESOURCE_STATE_UNORDERED_ACCESS);
        jf::Barrier(list,computed_.Get(),jf::Read,D3D12_RESOURCE_STATE_UNORDERED_ACCESS);""")
    s=sub(s,"handle.ptr+=(color*DlssExperiment::kMaxInputSets+set)*6*stride_;",
      "handle.ptr+=((color*DlssExperiment::kMaxInputSets+set)*2+(reuseWeights?1u:0u))*8*stride_;")
    s=sub(s,"list->SetComputeRoot32BitConstants(1,12,&args,0);","list->SetComputeRoot32BitConstants(1,13,&args,0);")
    s=sub(s,"        jf::Barrier(list,computed_.Get(),D3D12_RESOURCE_STATE_UNORDERED_ACCESS,jf::Read);",
      """        jf::Barrier(list,computed_.Get(),D3D12_RESOURCE_STATE_UNORDERED_ACCESS,jf::Read);
        if(!reuseWeights)jf::Barrier(list,weight_[color].Get(),D3D12_RESOURCE_STATE_UNORDERED_ACCESS,jf::Read);""")
    # Graphics blit consumes the same first twelve constants.
    return s
edit("v117_extrapolation.h",extrap)

def main(s):
    s=sub(s,"UINT nvofGrid_{2};","UINT nvofGrid_{4};")
    s=sub(s,"warp=0,grid=2;","warp=0,grid=4;")
    s=sub(s,"warp>1 || grid!=2","warp>1 || grid!=4")
    s=sub(s,"nvofGrid_=2; // JustFlow default on the RTX 5060 Ti.","nvofGrid_=4; // Full native GRAY8, 4x4 FAST.")
    s=sub(s,'+L" 2 "+engineStopEventName_;','+L" 4 "+engineStopEventName_;')
    s=s.replace("2x2 FAST","4x4 FAST").replace("JustFlow grayscale OFA extent; native output.","native-resolution GRAY8 OFA; no downscaling.")
    s=sub(s,"            UINT64 jfObserved[2]{};","            UINT64 jfWeightGeneration[2]{};\n            UINT64 jfObserved[2]{};")
    s=sub(s,"                    d.extrapolator.Draw(d.v129SpecList.Get()",
      """                    const bool reuseWeights=motionReady[color]!=0 && jfWeightGeneration[color]==motionReady[color];
                    d.extrapolator.Draw(d.v129SpecList.Get()""")
    s=sub(s,"priorScale,true);","priorScale,true,reuseWeights);")
    # Command recording can be cancelled by a newly arrived real frame.
    # Publish the cached generation ONLY after its write was enqueued.
    s=sub(s,"                        specDone=++d.v129SpecSerial;",
      """                        jfWeightGeneration[color]=motionReady[color];
                        specDone=++d.v129SpecSerial;""")
    return s
edit("main.cpp",main)

Path("fg/tests/jf_gray_extent.cpp").write_text(r'''#include "../source/jf_gray_extent.h"
#include <cassert>
int main(){
 assert(jf::GrayW(1920)==1920 && jf::GrayH(1080)==1080);
 assert(jf::GrayW(1280)==1280 && jf::GrayH(960)==960);
 assert(jf::GrayW(1440)==1440 && jf::GrayH(1080)==1080);
 assert(jf::GrayW(800)==800 && jf::GrayH(600)==600);
 assert(jf::GrayW(2560)==2560 && jf::GrayH(1440)==1440);
}
''',encoding="utf-8")
print("Native 4x4 FAST GRAY8, specialized native luma, per-pair cached StaticWeight; Stable LateWarp unchanged.")
