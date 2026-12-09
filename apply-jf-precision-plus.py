from pathlib import Path
import hashlib

root=Path("fg/source")
assets=Path("fg/justflow-original")
def one(s,a,b):
    if s.count(a)!=1:
        raise RuntimeError("V7 unique anchor missing: "+a[:140])
    return s.replace(a,b,1)
# V7 deliberately has no capture, CUDA/OFA bridge, driver, buffer layout
# or NvOFA API changes. Verify these exact generated files stay unchanged.
protected=[root/"nvof_bridge.h",root/"nvof_cuda_bridge.cpp",root/"dlss_bridge.h"]
before={p:hashlib.sha256(p.read_bytes()).digest() for p in protected}

# Confidence is built in the existing real-pair expansion dispatch, not
# in a new present-path dispatch. Reuse the four packed OFA samples already
# needed for expansion, measuring local vector discontinuity in OFA pixels.
def refine_confidence(s):
    s=one(s," float2 v=lerp(lerp(ReadFlow(c00),ReadFlow(c10),t.x),lerp(ReadFlow(c01),ReadFlow(c11),t.x),t.y);",
      r''' const float2 f00=ReadFlow(c00),f10=ReadFlow(c10),f01=ReadFlow(c01),f11=ReadFlow(c11);
 float2 v=lerp(lerp(f00,f10,t.x),lerp(f01,f11,t.x),t.y);
 // Smooth camera motion is coherent across adjacent 2x2 OFA cells.
 // At a true object boundary, mixing different vectors is unreliable.
 const float spread=max(max(length(f00-v),length(f10-v)),max(length(f01-v),length(f11-v)))/32.0;
 const float tolerance=clamp(1.5+.035*length(v)/32.0,1.5,5.0);
 const float edgeConfidence=1.0-smoothstep(tolerance,tolerance*2.5,spread);''')
    s=one(s,"confidenceOut[id.xy]=PhotometricConfidence((float2(id.xy)+.5)/float2(w,h),v/(32.*float2(gw,gh)));",
      "confidenceOut[id.xy]=edgeConfidence*PhotometricConfidence((float2(id.xy)+.5)/float2(w,h),v/(32.*float2(gw,gh)));")
    return s
a=assets/"expand-protect-fused.hlsl"
a.write_text(refine_confidence(a.read_text(encoding="utf-8")),encoding="utf-8")
p=root/"v117_extrapolation.h"
s=p.read_text(encoding="utf-8")
a=s.index('R"CONVERT(')+len('R"CONVERT(')
b=s.index(')CONVERT";',a)
s=s[:a]+refine_confidence(s[a:b])+s[b:]
p.write_text(s,encoding="utf-8")

# Keep the verified V6.2 pixel shader structure. Change ONLY the
# camera cancellation algebra and a source-center boundary guard.
# Do not inline a second residual calculation or manual 4-tap color filter.
p=root/"v130_protected_warp.h"
s=p.read_text(encoding="utf-8")
a=s.index("float2 PreviousCamera(float2 uv){")
b=s.index("float2 ReadMotion(float2 uv){",a)
s=s[:a]+r'''
float2 PreviousCamera(float2 uv){
    const float3 r=float3((uv.x*2-1)*tanHalf.x,(1-uv.y*2)*tanHalf.y,1);
    const float sy=priorRot.x,cy=priorRot.y,sp=priorRot.z,cp=priorRot.w;
    const float3 q=float3(cy*r.x-sy*r.z,
                         sy*sp*r.x+cp*r.y+cy*sp*r.z,
                         sy*cp*r.x-sp*r.y+cy*cp*r.z);
    if(q.z<=.001)return float2(-2,-2);
    return .5+float2(q.x/tanHalf.x,-q.y/tanHalf.y)*(.5/q.z);
}
'''+s[b:]
s=one(s,"        const float2 residual=FlowUV(v)-(PreviousCamera(q)-q);",
    "        const float2 previousUV=q+FlowUV(v);\n        const float2 mappedUV=PreviousCamera(previousUV);\n        const float2 residual=mappedUV-q;")
s=one(s,"bool valid=confidence>=.55&&all(candidate>=low)&&all(candidate<=high);",
    "bool valid=confidence>=.55&&all(candidate>=low)&&all(candidate<=high)&&all(previousUV>=low)&&all(previousUV<=high)&&all(abs(residual/pixel)<max(24.0,0.08/pixel.y));")
s=one(s,"    [branch] if(MaskAt(int2(q/pixel))>.5)return base;",
    "    [branch] if(radius>0 && length((q-.5)/pixel)<radius+max(0.0,feather)*.5+1.42)return base;\n    [branch] if(MaskAt(int2(q/pixel))>.5)return base;")
assert s.index("latch(p);")>s.index('HR(l->Close(),"V130 final close");')
assert s.index("latch(p);")<s.index("std::memcpy(poseMapped_")
assert "if(MaskAt(p)>.5)return base;" in s
assert "native_.Evaluate(" not in s
p.write_text(s,encoding="utf-8")

# Independent CPU reference of the projective inverse, used by existing
# deterministic tests. Tests check cancellation across the full viewport,
# combined yaw+pitch, identity, and bounded interpolation.
(root/"jf_precision_math.h").write_text(r'''#pragma once
#include <cmath>
#include <algorithm>
namespace jf {
struct PrecisionUV{double x,y;};
inline PrecisionUV RotateUV(PrecisionUV u,double tx,double ty,double yaw,double pitch,bool inverse){
    const double x=(u.x*2-1)*tx,y=(1-u.y*2)*ty,z=1;
    const double sy=std::sin(yaw),cy=std::cos(yaw),sp=std::sin(pitch),cp=std::cos(pitch);
    double X,Y,Z;
    if(!inverse){
        X=cy*x+sy*sp*y+sy*cp*z;Y=cp*y-sp*z;Z=-sy*x+cy*sp*y+cy*cp*z;
    }else{
        X=cy*x-sy*z;Y=sy*sp*x+cp*y+cy*sp*z;Z=sy*cp*x-sp*y+cy*cp*z;
    }
    return {.5+.5*X/(Z*tx),.5-.5*Y/(Z*ty)};
}
inline double BoundedFraction(double t,double weight){
    t=std::clamp(t,0.,1.);weight=std::clamp(weight,0.,1.);
    return (1-weight)*t+weight*t*t*(3-2*t);
}
}
''',encoding="utf-8")
rt=Path("fg/tests/jf_final_ram.cpp")
s='#include "../source/jf_precision_math.h"\n'+rt.read_text(encoding="utf-8")
s=one(s,"int main(){",r'''int main(){
 {
  for(int y=0;y<=8;++y)for(int x=0;x<=8;++x){
   const jf::PrecisionUV u{x/8.,y/8.};
   for(double yaw:{-.23,0.,.19})for(double pitch:{-.17,0.,.21}){
    const auto prev=jf::RotateUV(u,1.,.75,yaw,pitch,false);
    const auto now=jf::RotateUV(prev,1.,.75,yaw,pitch,true);
    assert(std::abs(now.x-u.x)<1e-10&&std::abs(now.y-u.y)<1e-10);
   }
  }
  assert(jf::BoundedFraction(0,.28)==0);
  assert(jf::BoundedFraction(1,.28)==1);
  for(int i=0;i<=100;++i){
   const double t=i/100.,v=jf::BoundedFraction(t,.28);
   assert(v>=0&&v<=1.000000000001);
  }
 }
''')
rt.write_text(s,encoding="utf-8")
for path,digest in before.items():
    assert hashlib.sha256(path.read_bytes()).digest()==digest, "Unexpected CUDA bridge change: "+str(path)
print("V7 Precision Plus: exact inverse camera-space residual, grid-edge and photometric confidence, bounded residual, protected single-source hardware bilinear sampling. CUDA bridge unchanged.")

# Diagnostic-only: keep every original shader test enabled.
p=Path("fg/tests/compile_shaders.cpp")
s=p.read_text(encoding="utf-8")
s=one(s,"int main() {","int main() {\n    std::setvbuf(stdout,nullptr,_IONBF,0);\n    std::setvbuf(stderr,nullptr,_IONBF,0);")
s=s.replace("HRESULT hr=D3DCompileFromFile(", "std::printf(\"Compiling shader at test line %d\\n\",__LINE__);\n        HRESULT hr=D3DCompileFromFile(")
s=s.replace("if(FAILED(hr)) return 1;", "if(FAILED(hr)){std::fprintf(stderr,\"D3DCompile failed HRESULT 0x%08lX at %d\\n\",static_cast<unsigned long>(hr),__LINE__);return 1;}")
s=s.replace("if(FAILED(hr))return 1;", "if(FAILED(hr)){std::fprintf(stderr,\"D3DCompile failed HRESULT 0x%08lX at %d\\n\",static_cast<unsigned long>(hr),__LINE__);return 1;}")
p.write_text(s,encoding="utf-8")
