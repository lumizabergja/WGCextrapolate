from pathlib import Path
root=Path("fg/source")
def sub(s,a,b):
    assert s.count(a)==1,"off quality anchor mismatch: "+a[:150]
    return s.replace(a,b,1)
def edit(n,f):
    p=root/n;p.write_text(f(p.read_text(encoding="utf-8")),encoding="utf-8")

# Use the same unwarped input that the off path would display. Keep
# the native NGX evaluation, but reject block artifacts using a continuous
# flat-depth rotational reference. Never use a downsampled color image.
# Native matrices are row-vector rotations; inverse target-view transform
# is the transpose. The inverse projection below matches that convention.
def compositor(s):
    s=sub(s,"Texture2D<float4> nativeWarp:register(t5);",
      """Texture2D<float4> nativeWarp:register(t5);
Texture2D<float> maskCurrent:register(t3);
Texture2D<float> maskOther:register(t4);""")
    a=s.index("float4 PSNative(V i):SV_Target{")
    b=s.index("float4 PSSanitize",a)
    s=s[:a]+r'''
float MaskAt(int2 p)
{
    [branch] if(flowIndex<.5)return 0;
    return flowIndex<1.5?maskCurrent.Load(int3(p,0)):maskOther.Load(int3(p,0));
}
float2 SourceUV(float2 uv)
{
    const float3 r=float3((uv.x*2-1)*tanHalf.x,(1-uv.y*2)*tanHalf.y,1);
    float sy,cy,sp,cp;
    sincos(delta.x,sy,cy);sincos(delta.y,sp,cp);
    const float3 q=float3(cy*r.x+sy*sp*r.y+sy*cp*r.z,
                           cp*r.y-sp*r.z,
                          -sy*r.x+cy*sp*r.y+cy*cp*r.z);
    return .5+float2(q.x/tanHalf.x,-q.y/tanHalf.y)*(.5/max(q.z,.001));
}
float4 PSNative(V i):SV_Target{
    const int2 p=int2(i.p.xy);
    const float4 base=picture.Load(int3(p,0));
    const float distancePx=length((i.uv-.5)/pixel);
    [branch] if(radius>0 && distancePx<=radius)
        return realNow.Load(int3(p,0));
    // Restore protected detail from the exact unwarped FG/real image,
    // rather than trusting the proprietary warp's mask resampling.
    [branch] if(MaskAt(p)>.5)return base;
    const float2 suv=SourceUV(i.uv);
    const float2 low=pixel*.5,high=1-low;
    [branch] if(any(suv<low)||any(suv>high))return base;
    const int2 srcP=int2(suv/pixel);
    [branch] if(MaskAt(srcP)>.5)return base;
    const float4 ref=picture.SampleLevel(bilinear,suv,0);
    const float4 ngx=nativeWarp.Load(int3(p,0));
    const float3 diff=abs(ngx.rgb-ref.rgb);
    const float error=max(diff.x,max(diff.y,diff.z));
    // Preserve native NGX output when it agrees with continuous
    // reprojection. Disagreeing pixels use the continuous reference,
    // not a blurry full-screen blend or an invented disocclusion.
    const float confidence=1-smoothstep(.045,.12,error);
    float4 outColor=lerp(ref,ngx,confidence);
    // Feather the outer disocclusion edge toward intact source pixels.
    const float2 edge=min(suv-low,high-suv)/pixel;
    outColor=lerp(base,outColor,saturate(min(edge.x,edge.y)*.5));
    [branch] if(radius>0 && feather>0 && distancePx<radius+feather)
        outColor=lerp(realNow.Load(int3(p,0)),outColor,smoothstep(radius,radius+feather,distancePx));
    return float4(outColor.rgb,1);
}
'''+s[b:]
    # Both masks are already bound as SRVs in all final table variants.
    # Translate source flow index to the actual t3/t4 table slot after
    # native evaluation. Never read an uninitialized/unselected mask.
    s=sub(s,"            Barrier(l,ngxColor,npsr,Read);",
      """            Barrier(l,ngxColor,npsr,Read);
            p.keyR=mask?(UINT(p.keyR)==index_?1.f:2.f):0.f;""")
    return s
edit("v130_protected_warp.h",compositor)

# Smaller extreme-warp cap preserves quality. No smoothing of raw input.
p=Path("fg/FrameWarp.ini")
s=p.read_text(encoding="utf-8")
s=sub(s,"; 48 pixels at 1080p, scaled by output height. 0 disables cap.\nmax_warp_pixels_at_1080=48",
    "; 24 pixels at 1080p, scaled by output height. 0 disables cap.\nmax_warp_pixels_at_1080=24")
p.write_text(s,encoding="utf-8")
edit("main.cpp",lambda s:sub(s,'L"max_warp_pixels_at_1080",48,','L"max_warp_pixels_at_1080",24,'))
# The setting is loaded by App initialization and consumed in the GPU loop.
edit("jf_warp_bound.h",lambda s:sub(s,"namespace jf {","namespace jf {\ninline unsigned maxWarpPixels=24;"))
edit("main.cpp",lambda s:sub(sub(s,"const UINT maxWarpPixels=std::min<UINT>","jf::maxWarpPixels=std::min<UINT>"),"float(maxWarpPixels)","float(jf::maxWarpPixels)"))
print("LateWarp quality guard: native unwarped HUD restore, analytic rotational reference, edge preservation, native NGX retained; no FG algorithm changes.")
