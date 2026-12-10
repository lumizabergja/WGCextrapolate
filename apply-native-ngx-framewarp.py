from pathlib import Path
import hashlib
root=Path("fg/source")
def one(s,a,b):
    if s.count(a)!=1: raise RuntimeError("Native NGX patch anchor: "+a[:120])
    return s.replace(a,b,1)
keep=[root/n for n in ("v117_extrapolation.h","nvof_bridge.h","nvof_cuda_bridge.cpp","dlss_bridge.h")]
hashes={p:hashlib.sha256(p.read_bytes()).digest() for p in keep}
p=root/"main.cpp"
s=p.read_text(encoding="utf-8")
a=s.index("                    auto latchInput=[&](V130ProtectedWarp::Params& params){")
b=s.index("\n                    };",a)+len("\n                    };")
s=s[:a]+r'''                    auto latchInput=[&](V130ProtectedWarp::Params& params){
                        LARGE_INTEGER inputNow{};QueryPerformanceCounter(&inputNow);
                        double counts[4]{};
                        const double ageMs=1000.*double(std::max<LONGLONG>(0,inputNow.QuadPart-latestTime))/double(freq);
                        const bool fresh=jf::mouseFrames && ageMs<=50. &&
                            MouseAnglesInput(previousTime,latestTime,inputNow.QuadPart,counts);
                        constexpr double rad=.017453292519943295;
                        const auto delta=fresh?jf::ResidualAngles(counts,
                            gMouseSensitivity*gMouseYawDegreesPerCount*rad,
                            gMouseSensitivity*gMousePitchDegreesPerCount*rad,
                            double(v130CacheAlpha),tx,ty,float(d.width),float(d.height),
                            float(jf::maxWarpPixels)*float(d.height)/1080.f):jf::Angles{};
                        params.dx=delta.x;params.dy=delta.y;
                        doWarp=delta.x!=0.f||delta.y!=0.f;
                    };'''+s[b:]
s=one(s,"DirectLatency V1: optical-flow extrapolation only; camera reprojection disabled; original presenter.","DirectLatency V1 native NGX Frame Warp trial: synthetic scene inputs; no custom warp fallback.")
assert "jf::DirectCamera camera{}; // pure world prediction" in s
p.write_text(s,encoding="utf-8")
p=root/"v130_protected_warp.h"
s=p.read_text(encoding="utf-8")
s=one(s,"// No native NGX feature creation: analytic reprojection only.","native_.Init(dev,queue,w_,h_,workW_,workH_);")
assert s.count("mask_[1-i].Get(),cache_.Get()};")==2
s=s.replace("mask_[1-i].Get(),cache_.Get()};","mask_[1-i].Get(),native_.Output()};")
a=s.index("            // The current input and masks are already in the readable")
b=s.index("            // Same UI rectangles",a)
s=s[:a]+r'''            // Native evaluation consumes pose values at command recording,
            // not after Close. Sample here, immediately before the NGX call.
            latch(p);
            p.keyR=mask?(UINT(p.keyR)==index_?1.f:2.f):0.f;
            const bool nativeMove=p.dx!=0.f||p.dy!=0.f;
            if(nativeMove){
                Barrier(l,input,Read,npsr);
                native_.Evaluate(l,input,mask,p.dx,p.dy,p.tanX,p.tanY);
                Barrier(l,input,npsr,Read);
            }
            if(mask)Barrier(l,mask,npsr,Read);
            Barrier(l,native_.Output(),D3D12_RESOURCE_STATE_UNORDERED_ACCESS,Read);
            Barrier(l,back,D3D12_RESOURCE_STATE_PRESENT,D3D12_RESOURCE_STATE_RENDER_TARGET);
            draw(nativeComposite_.Get(),cacheIsReal_?4+index_:jf::PredictionTable(retainedPrediction_,index_),target);
            Barrier(l,back,D3D12_RESOURCE_STATE_RENDER_TARGET,D3D12_RESOURCE_STATE_PRESENT);
            Barrier(l,native_.Output(),Read,D3D12_RESOURCE_STATE_UNORDERED_ACCESS);
'''+s[b:]
# Preserve the fence-owned constant buffer but do not sample a different
# pose after recording native NGX. That would make shader and NGX disagree.
s=one(s,"        latch(p);\n        p.historyX=sinf(p.dx);","        p.historyX=sinf(p.dx);")
a=s.index("float4 PSNative(V i):SV_Target{")
b=s.index("float4 PSSanitize",a)
s=s[:a]+r'''float4 PSNative(V i):SV_Target{
    const int2 p=int2(i.p.xy);
    const float4 base=picture.Load(int3(p,0));
    [branch] if(all(delta==0.0))return base;
    const float distancePx=length((i.uv-.5)/pixel);
    [branch] if(radius>0 && distancePx<=radius)return realNow.Load(int3(p,0));
    [branch] if(MaskAt(p)>.5)return base;
    // Native result only; no analytic image sampling or blend.
    float4 result=nativeWarp.Load(int3(p,0));
    [branch] if(radius>0 && feather>0 && distancePx<radius+feather)
        result=lerp(realNow.Load(int3(p,0)),result,smoothstep(radius,radius+feather,distancePx));
    return float4(result.rgb,1);
}
'''+s[b:]
assert s.count("latch(p);")==1
assert s.index("latch(p);")<s.index("native_.Evaluate(")<s.index('HR(l->Close(),"V130 final close");')
p.write_text(s,encoding="utf-8")
# The reused native wrapper creates actual NGX feature Reserved15 and
# supplies synthetic far depth / zero motion. Do not imply engine-native 3D.
for p,d in hashes.items():
    assert hashlib.sha256(p.read_bytes()).digest()==d,"Changed V1 engine "+str(p)
print("Native NGX Frame Warp evaluation wired into DirectLatency V1; no custom warp fallback. Requires compatible SDK runtime and live GPU validation.")
