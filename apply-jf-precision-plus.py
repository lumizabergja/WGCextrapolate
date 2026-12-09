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

# V5 used projected-coordinate subtraction B(u)-P(u). This subtracts
# vectors expressed in different camera poses. V7 maps the actual previous
# correspondence through the exact inverse of the rotation before forming
# the residual in current camera coordinates. R^T is the inverse of the
# orthonormal yaw/pitch rotation; no small-angle approximation is needed.
p=root/"v130_protected_warp.h"
s=p.read_text(encoding="utf-8")
a=s.index("float2 PreviousCamera(float2 uv){")
b=s.index("float2 ReadMotion(float2 uv){",a)
s=s[:a]+r'''
float3 V7PreviousToCurrent(float2 uv){
    const float3 r=float3((uv.x*2-1)*tanHalf.x,(1-uv.y*2)*tanHalf.y,1);
    const float sy=priorRot.x,cy=priorRot.y,sp=priorRot.z,cp=priorRot.w;
    // Transpose of R_yaw * R_pitch, using the existing screen convention.
    const float3 q=float3(cy*r.x-sy*r.z,
                         sy*sp*r.x+cp*r.y+cy*sp*r.z,
                         sy*cp*r.x-sp*r.y+cy*cp*r.z);
    if(q.z<=.001)return float3(0,0,0);
    const float2 mappedUV=.5+float2(q.x/tanHalf.x,-q.y/tanHalf.y)*(.5/q.z);
    return float3(mappedUV,all(abs(mappedUV)<4)?1.0:0.0);
}
'''+s[b:]
# Bound source footprints to the existing native-center disk and HUD mask.
# If a residual sample would drag foreground pixels into the world, try
# camera-only at that destination, not a temporally blended old image.
s=one(s,"float4 PSNative(V i):SV_Target{",r'''
bool V7InImage(float2 u){
    return all(u>=pixel*.5)&&all(u<=1-pixel*.5);
}
bool V7FootprintClear(float2 u){
    if(!V7InImage(u))return false;
    const int2 last=int2(round(1/pixel))-1;
    const int2 a=int2(floor(u/pixel-.5));
    // The color filter below uses exactly this 2x2 native footprint.
    const int2 a00=clamp(a,int2(0,0),last);
    const int2 a10=clamp(a+int2(1,0),int2(0,0),last);
    const int2 a01=clamp(a+int2(0,1),int2(0,0),last);
    const int2 a11=clamp(a+int2(1,1),int2(0,0),last);
    if(radius>0 && length((u-.5)/pixel)<radius+max(0.0,feather)*.5+1.42)return false;
    return max(max(MaskAt(a00),MaskAt(a10)),max(MaskAt(a01),MaskAt(a11)))<=.5;
}
float3 V7ObjectResidual(float2 u){
    const float2 previousUV=u+FlowUV(ReadMotion(u));
    if(!V7InImage(previousUV))return float3(0,0,0);
    const float3 mappedUV=V7PreviousToCurrent(previousUV);
    if(mappedUV.z<.5)return float3(0,0,0);
    const float2 residual=mappedUV.xy-u;
    // Reject implausibly large residuals after removing camera rotation.
    // A corrupted motion field must not turn into a full-screen streak.
    return float3(residual,length(residual/pixel)<=max(24.0,0.08/pixel.y)?1.0:0.0);
}
float4 V7PrecisionSample(float2 u){
    const float2 pos=u/pixel-.5;
    const float2 t0=frac(pos);
    const int2 a=int2(floor(pos)),last=int2(round(1/pixel))-1;
    // No processing of essentially integer-aligned pixels.
    [branch] if(all(min(t0,1-t0)<.025))
        return realNow.Load(int3(clamp(int2(round(pos)),int2(0,0),last),0));
    const float4 c00=realNow.Load(int3(clamp(a,int2(0,0),last),0));
    const float4 c10=realNow.Load(int3(clamp(a+int2(1,0),int2(0,0),last),0));
    const float4 c01=realNow.Load(int3(clamp(a+int2(0,1),int2(0,0),last),0));
    const float4 c11=realNow.Load(int3(clamp(a+int2(1,1),int2(0,0),last),0));
    const float3 lum=float3(.2126,.7152,.0722);
    const float x0=dot(c10.rgb-c00.rgb,lum),x1=dot(c11.rgb-c01.rgb,lum);
    const float y0=dot(c01.rgb-c00.rgb,lum),y1=dot(c11.rgb-c10.rgb,lum);
    const float gx=min(abs(x0),abs(x1)),gy=min(abs(y0),abs(y1));
    float2 t=t0;
    // Bounded edge-adaptive subpixel reconstruction. Adjust only the
    // interpolation fraction, never sharpen by adding negative lobes.
    // All output channels remain inside the four source-texel bounds.
    if(x0*x1>0 && gx>2*gy+.04)
        t.x=lerp(t.x,t.x*t.x*(3-2*t.x),.28*smoothstep(.04,.22,gx));
    else if(y0*y1>0 && gy>2*gx+.04)
        t.y=lerp(t.y,t.y*t.y*(3-2*t.y),.28*smoothstep(.04,.22,gy));
    return float4(lerp(lerp(c00,c10,t.x),lerp(c01,c11,t.x),t.y).rgb,1);
}
float4 PSNative(V i):SV_Target{''')
a=s.index("    const float2 low=pixel*.5,high=1-low;",s.index("float4 PSNative(V i):SV_Target{"))
b=s.index("float4 PSSanitize",a)
s=s[:a]+r'''    const float2 cameraUV=all(delta==0.0)?i.uv:SourceUV(i.uv);
    if(!V7InImage(cameraUV))return base;
    float2 q=cameraUV;
    [branch] if(objectAlpha>0 && flowIndex>.5){
        [branch] if(WeightAt(i.uv)>=.5)return base;
        const float conf=ConfidenceAt(cameraUV);
        [branch] if(conf>=.55&&WeightAt(cameraUV)<.5){
            const float3 first=V7ObjectResidual(cameraUV);
            const float2 r0=first.xy;
            const float amount=objectAlpha*smoothstep(.55,.9,conf);
            const float2 candidate=cameraUV+amount*r0;
            [branch] if(first.z>.5&&V7InImage(candidate)&&ConfidenceAt(candidate)>=.55&&WeightAt(candidate)<.65){
                const float3 second=V7ObjectResidual(candidate);
                const float2 r1=second.xy;
                if(second.z>.5){
                    // A single bounded fixed-point correction approximates
                    // backward sampling of a locally varying velocity.
                    // Compare camera-free residuals, not raw camera flow.
                    const float error=length((r1-r0)/pixel);
                    const float speed=length(r0/pixel);
                    const float tolerance=clamp(1.75+.12*speed,1.75,7.0);
                    if(error<=tolerance){
                        const float2 refined=cameraUV+amount*lerp(r0,r1,.5);
                        if(V7FootprintClear(refined)&&ConfidenceAt(refined)>=.55&&WeightAt(refined)<.65)
                            q=refined;
                    }
                }
            }
        }
    }
    // If the residual candidate is invalid, preserve the valid camera-only
    // correspondence. If even that is unavailable, restore the real pixel.
    if(!V7FootprintClear(q)){
        q=cameraUV;
        if(!V7FootprintClear(q))return base;
    }
    return V7PrecisionSample(q);
}
'''+s[b:]
# Force the existing late latch to remain after command recording and before
# submission, and preserve the same selected-resource fence ownership.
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
print("V7 Precision Plus: exact inverse camera-space residual, grid-edge and photometric confidence, bounded residual correction, protected single-source adaptive subpixel filtering. CUDA bridge unchanged.")

# Diagnostic-only: keep every original shader test enabled.
p=Path("fg/tests/compile_shaders.cpp")
s=p.read_text(encoding="utf-8")
s=one(s,"int main() {","int main() {\n    std::setvbuf(stdout,nullptr,_IONBF,0);\n    std::setvbuf(stderr,nullptr,_IONBF,0);")
s=s.replace("HRESULT hr=D3DCompileFromFile(", "std::printf(\"Compiling shader at test line %d\\n\",__LINE__);\n        HRESULT hr=D3DCompileFromFile(")
s=s.replace("if(FAILED(hr)) return 1;", "if(FAILED(hr)){std::fprintf(stderr,\"D3DCompile failed HRESULT 0x%08lX at %d\\n\",static_cast<unsigned long>(hr),__LINE__);return 1;}")
s=s.replace("if(FAILED(hr))return 1;", "if(FAILED(hr)){std::fprintf(stderr,\"D3DCompile failed HRESULT 0x%08lX at %d\\n\",static_cast<unsigned long>(hr),__LINE__);return 1;}")
p.write_text(s,encoding="utf-8")
