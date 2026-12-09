from pathlib import Path
import re, os
root=Path("fg/source")
assets=Path("fg/justflow-original")
variant=os.environ["FG_BUILD_VARIANT"]
assert variant in ("nvofa2","nvofa4","dis")
def sub(s,a,b):
    assert s.count(a)==1, "selector anchor mismatch: "+a[:130]
    return s.replace(a,b,1)
def edit(n,f):
    p=root/n
    p.write_text(f(p.read_text(encoding="utf-8")),encoding="utf-8")

(root/"jf_motion_extent.h").write_text(r'''#pragma once
#include <cstdlib>
#include <stdexcept>
#include <algorithm>
namespace jf {
inline unsigned MotionPercent(unsigned defaultValue){
    static const unsigned percent=[defaultValue](){
        const char* value=std::getenv("FG_MOTION_PERCENT");
        if(!value||!*value)return defaultValue;
        char* end=nullptr;const long n=std::strtol(value,&end,10);
        if(*end||n<10||n>100)throw std::runtime_error("Motion resolution must be 10-100 percent.");
        return static_cast<unsigned>(n);
    }();
    return percent;
}
inline unsigned MotionExtent(unsigned n,unsigned percent){
    return std::max(1u,static_cast<unsigned>((static_cast<unsigned long long>(n)*percent+99)/100));
}
inline unsigned MotionW(unsigned n){return MotionExtent(n,MotionPercent(DEFAULT_PERCENT));}
inline unsigned MotionH(unsigned n){return MotionExtent(n,MotionPercent(DEFAULT_PERCENT));}
}
'''.replace("DEFAULT_PERCENT","35" if variant=="dis" else "100"),encoding="utf-8")

if variant=="dis":
    edit("jf_software_flow.h",lambda s:sub(sub(s,'#include "jf_original.h"','#include "jf_original.h"\n#include "jf_motion_extent.h"'),
        "sizes_[0]={std::max(1u,(w*35+99)/100),std::max(1u,(h*35+99)/100)};",
        "sizes_[0]={MotionW(w),MotionH(h)};"))
    def main(s):
        s='#include "jf_motion_extent.h"\n'+s
        s=s.replace("std::max(1u,(d.sourceWidth*35+99)/100)","jf::MotionW(d.sourceWidth)")
        s=s.replace("std::max(1u,(d.sourceHeight*35+99)/100)","jf::MotionH(d.sourceHeight)")
        return s.replace("DIS-style 35%","DIS software flow")
    edit("main.cpp",main)
else:
    # Restore the area-average CUDA luma kernel from our existing FG patch,
    # with proportional source bounds per destination pixel. This implements
    # the actual chosen analysis resolution without scaling native output/HUD.
    original=Path("apply-jf-pure-fg.py").read_text(encoding="utf-8")
    m=re.search(r"ptx=r'''(.*?)'''",original,re.S)
    assert m
    ptx=m[1]
    ptx=sub(ptx," mul.lo.u32 %r11,%r9,%r4;\n mul.lo.u32 %r12,%r10,%r5;",
      """ mul.lo.u32 %r11,%r9,%r4;
 div.u32 %r11,%r11,%r2;
 add.u32 %r23,%r9,1;
 mul.lo.u32 %r23,%r23,%r4;
 div.u32 %r23,%r23,%r2;
 sub.u32 %r4,%r23,%r11;
 mul.lo.u32 %r12,%r10,%r5;
 div.u32 %r12,%r12,%r3;
 add.u32 %r23,%r10,1;
 mul.lo.u32 %r23,%r23,%r5;
 div.u32 %r23,%r23,%r3;
 sub.u32 %r5,%r23,%r12;""")
    def cuda(s):
        s='#include "jf_motion_extent.h"\n'+s
        s=s.replace("jf::GrayW(","jf::MotionW(").replace("jf::GrayH(","jf::MotionH(")
        s,n=re.subn(r'(static const char halfPtx\[\]=R"PTX\()(.*?)(\)PTX";)',lambda m:m[1]+ptx+m[3],s,count=1,flags=re.S)
        assert n==1
        s=sub(s,"UINT bx=jf::BlockW(captureWidth_),by=jf::BlockH(captureHeight_);",
          "UINT bx=captureWidth_,by=captureHeight_;")
        if variant=="nvofa4":
            s=sub(s,"requestedGrid!=2||","requestedGrid!=4||")
            s=sub(s,"init.outGridSize=NV_OF_OUTPUT_VECTOR_GRID_SIZE_2;","init.outGridSize=NV_OF_OUTPUT_VECTOR_GRID_SIZE_4;")
        return s.replace("native GRAY8, 2x2 FAST cost OFF","selectable-resolution GRAY8 optical flow")
    edit("nvof_cuda_bridge.cpp",cuda)
    def bridge(s):
        s='#include "jf_motion_extent.h"\n'+s
        s=s.replace("jf::GrayW(","jf::MotionW(").replace("jf::GrayH(","jf::MotionH(")
        if variant=="nvofa4":s=sub(s,"if (nvofGrid!=2)","if (nvofGrid!=4)")
        return s
    edit("dlss_bridge.cpp",bridge)
    def convert(s):
        # Native gcur/gprev are deliberately retained for HUD confidence.
        # Only the packed-vector coordinates use the analysis extent.
        s=s.replace("1.0 / float2(gw, gh)","1.0 / float2(w, h)")
        if variant=="nvofa4":
            s=sub(s,"/float2(w,h)/2-.5;","/float2(w,h)/4-.5;")
        return s
    p=assets/"expand-protect-fused.hlsl"
    p.write_text(convert(p.read_text(encoding="utf-8")),encoding="utf-8")
    def extrap(s):
        s='#include "jf_motion_extent.h"\n'+s
        s=sub(s,"const UINT extent[]={flowW_,flowH_,jf::GrayW(w_),jf::GrayH(h_),w_,h_,priorHudValid?1u:0u};",
          "const UINT extent[]={flowW_,flowH_,jf::MotionW(w_),jf::MotionH(h_),w_,h_,priorHudValid?1u:0u};")
        a=s.index('R"CONVERT(')+len('R"CONVERT(');b=s.index(')CONVERT";',a)
        return s[:a]+convert(s[a:b])+s[b:]
    edit("v117_extrapolation.h",extrap)
    def main(s):
        s='#include "jf_motion_extent.h"\n'+s
        s=sub(s,"gDLSS.MotionAnalysisWidth()!=jf::GrayW(width) || gDLSS.MotionAnalysisHeight()!=jf::GrayH(height)",
          "gDLSS.MotionAnalysisWidth()!=jf::MotionW(width) || gDLSS.MotionAnalysisHeight()!=jf::MotionH(height)")
        # Abort on a reported PID mismatch, not switch to another capture.
        s=sub(s,"                    if(observedPid&&observedPid!=nvfbc.TargetPid())++pidMismatchStreak;else pidMismatchStreak=0;\n                    if(pidMismatchStreak>=3) throw std::runtime_error(\"NvFBC CUDA PID lock was lost.\");",
          """                    if(observedPid && observedPid!=nvfbc.TargetPid())
                        throw std::runtime_error("Strict NvFBC CUDA PID capture: target PID mismatch; no fallback.");
                    pidMismatchStreak=0;""")
        if variant=="nvofa4":
            s=sub(s,"UINT nvofGrid_{2};","UINT nvofGrid_{4};")
            s=sub(s,"warp=0,grid=2;","warp=0,grid=4;")
            s=sub(s,"warp>1 || grid!=2","warp>1 || grid!=4")
            s=sub(s,"nvofGrid_=2; // Full native GRAY8, 2x2 FAST.","nvofGrid_=4; // 4x4 FAST selected.")
            s=sub(s,'+L" 2 "+engineStopEventName_;','+L" 4 "+engineStopEventName_;')
            s=s.replace("2x2 FAST","4x4 FAST")
        return s
    edit("main.cpp",main)

# Log the actual motion extent in every variant. No silently changed percent.
def log(s):
    anchor="        gDLSS.SetCompactMotionInputs("
    a=s.index(anchor)
    return s[:a]+'''        gLog.Write(L"Strict NvFBC CUDA PID; motion analysis "+
            std::to_wstring(jf::MotionPercent('''+("35" if variant=="dis" else "100")+'''))+L"%: "+
            std::to_wstring(jf::MotionW(width))+L"x"+std::to_wstring(jf::MotionH(height)));
'''+s[a:]
edit("main.cpp",log)
Path("fg/tests/jf_motion_extent.cpp").write_text(r'''#include "../source/jf_motion_extent.h"
#include <cassert>
int main(){
 assert(jf::MotionExtent(1920,35)==672 && jf::MotionExtent(1080,35)==378);
 assert(jf::MotionExtent(1280,10)==128 && jf::MotionExtent(960,10)==96);
 assert(jf::MotionExtent(1280,100)==1280 && jf::MotionExtent(960,100)==960);
 assert(jf::MotionExtent(1279,35)==448);
}
''',encoding="utf-8")
print("Motion selector variant:",variant,"; actual selectable analysis extent; native presentation and HUD retained.")
