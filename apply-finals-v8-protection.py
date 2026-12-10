from pathlib import Path
root=Path("fg/source")
assets=Path("fg/justflow-original")
def one(s,a,b):
    if s.count(a)!=1: raise RuntimeError("V8 protection anchor: "+a[:120]+" count="+str(s.count(a)))
    return s.replace(a,b,1)
def edit(p,f):
    p.write_text(f(p.read_text(encoding="utf-8")),encoding="utf-8")
# Reuse the existing fused motion/protection pass, confidence history and
# already fenced per-pair textures. Enhanced mode is fixed at startup.
def fused(s):
    s=one(s,"priorHudValid!=0?previousHud.Load","(priorHudValid&1u)!=0?previousHud.Load")
    a="    const float confidence=HudConfidence(int2(id.xy));"
    # The asset and embedded shader have exactly the same indentation.
    if a not in s: a=" const float confidence=HudConfidence(int2(id.xy));"
    old=a+"\n hudOut[id.xy]=confidence;\n weightOut[id.xy]=max(StaticWeight(uv,v/float2(w,h)),smoothstep(.65,.95,confidence));"
    assert old in s
    new=r""" const float confidence=HudConfidence(int2(id.xy));
 const float stationary=StaticWeight(uv,v/float2(w,h));
 if((priorHudValid&2u)==0){
    hudOut[id.xy]=confidence;
    weightOut[id.xy]=max(stationary,smoothstep(.65,.95,confidence));
 }else{
    // Local camera/background evidence: inspect the neighboring OFA
    // cells rather than assuming every stationary world pixel is UI.
    float2 lo=ReadFlow(clamp(a+int2(-1,0),0,limit));
    float2 hi=ReadFlow(clamp(a+int2(1,0),0,limit));
    float2 up=ReadFlow(clamp(a+int2(0,-1),0,limit));
    float2 dn=ReadFlow(clamp(a+int2(0,1),0,limit));
    float scale=length(float2(w,h)/float2(gw,gh))/45.254834;
    float local=max(max(length(lo),length(hi)),max(length(up),length(dn)))*scale;
    float speed=length(v);
    bool slow=local>1.5 && speed<=max(.5,.10*local);
    int2 p=int2(id.xy),last=int2(w-1,h-1);
    float cur=gcur.Load(int3(p,0)),old=gprev.Load(int3(p,0));
    float edge=0,change=0;
    const int2 n[4]={int2(-2,0),int2(2,0),int2(0,-2),int2(0,2)};
    [unroll]for(int k=0;k<4;++k){
       int2 qn=clamp(p+n[k],0,last);
       float c=gcur.Load(int3(qn,0));
       edge=max(edge,abs(c-cur));
       change=max(change,abs(c-gprev.Load(int3(qn,0))));
    }
    float prior=(priorHudValid&1u)!=0?previousHud.Load(int3(p,0)):0.;
    bool stable=abs(cur-old)<=3./255.;
    bool evidence=stable&&edge>.035&&change>.025&&(slow||stationary>.78);
    // Fast acquisition for strongly stationary contrast, bounded
    // hysteresis and immediate release when color actually changes.
    float score=stable?max(confidence,max(0.,prior-.10)):0.;
    if(evidence)score=max(score,min(1.,prior+.40));
    if(stable&&confidence>=.65)score=max(score,.70);
    // Single shared threshold: the HUD history stores confidence, the
    // extrapolation cache stores exactly 0/1 and LateWarp reads the same
    // quantized confidence threshold (>= 166/255).
    uint quantized=(uint)round(saturate(score)*255.);
    hudOut[id.xy]=float(quantized)/255.;
    weightOut[id.xy]=quantized>=166u?1.:0.;
 }"""
    return one(s,old,new)
p=assets/"expand-protect-fused.hlsl"
edit(p,fused)
def extrap(s):
    a=s.index('R"CONVERT(')+len('R"CONVERT(');b=s.index(')CONVERT";',a)
    s=s[:a]+fused(s[a:b])+s[b:]
    return one(s,"w_,h_,priorHudValid?1u:0u};","w_,h_,(priorHudValid?1u:0u)|(jf::adaptiveProtection?2u:0u)};")
edit(root/"v117_extrapolation.h",extrap)
def mask(s):
    s=one(s," const float2 g=float2(gx,gy);",r""" // Shared binary selection for the matching completed real pair.
 if((hudValid&3u)==3u){
    dst[id.xy]=hud.Load(int3(p,0))>=165.5/255.?1.:0.;
    return;
 }
 const float2 g=float2(gx,gy);""")
    return one(s,"hudValid!=0 && hold==0","(hudValid&1u)!=0 && hold==0")
edit(assets/"nowarp.hlsl",mask)
def helper(s):
    s=one(s,"inline UINT centerRadius=0,centerFeather=0;","inline UINT centerRadius=0,centerFeather=0;\ninline bool adaptiveProtection=true;")
    a=s.index('inline constexpr char nowarpShader[]=R"JFHLSL(')+len('inline constexpr char nowarpShader[]=R"JFHLSL(')
    b=s.index(')JFHLSL";',a)
    return s[:a]+mask(s[a:b])+s[b:]
edit(root/"jf_original.h",helper)
edit(root/"v130_protected_warp.h",lambda s:one(s,"temporalHudReady?1u:0u};","(temporalHudReady?1u:0u)|(jf::adaptiveProtection?2u:0u)};"))
edit(root/"main.cpp",lambda s:one(s,"    jf::LoadRects(mouseIni);","    jf::LoadRects(mouseIni);\n    jf::adaptiveProtection=GetPrivateProfileIntW(L\"LateWarp\",L\"adaptive_native_protection\",1,mouseIni.c_str())!=0;"))
edit(Path("fg/FrameWarp.ini"),lambda s:one(s,"ai_depth=1","ai_depth=1\n; 1 = V8 shared binary adaptive protection, 0 = original V7 protection. Restart FG after changing.\nadaptive_native_protection=1"))
print("V8 optional shared binary adaptive protection, local motion/contrast evidence, confidence hysteresis and generation-matched native restore; V7 remains selectable.")
