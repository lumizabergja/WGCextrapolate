"""Smooth mouse trial: bounded perspective camera correction, sparse native
AI protection in existing flow cache. No additional frame buffering,
no new GPU resource, no extra dispatch. Existing trained weights retained.
"""
from pathlib import Path
import re
root=Path("fg/source");assets=Path("fg/justflow-original")
def sub(s,a,b):
    assert s.count(a)==1, "smooth AI anchor mismatch: "+a[:140]+f" ({s.count(a)})"
    return s.replace(a,b,1)
def edit(p,f):
    p.write_text(f(p.read_text(encoding="utf-8")),encoding="utf-8")

def protection(s):
    s=sub(s,"bool StudentProtect(int2 pos,float2 v){","uint StudentProtect(int2 pos,float2 v){")
    s=sub(s,"if(aiProfile<0||aiProfile>2)return false;","if(aiProfile<0||aiProfile>2)return 0;")
    s=sub(s,"if(max(prob.y,prob.z)>=StudentT[aiProfile])return true;",
          "if(max(prob.y,prob.z)>=max(.65,StudentT[aiProfile]))return 1;")
    s=sub(s,"if(StudentSigmoid(StudentOutput(h0,9))>=StudentT[3] || StudentSigmoid(StudentOutput(h0,10))>=StudentT[4])return true;",
          "if(StudentSigmoid(StudentOutput(h0,9))>=max(.80,StudentT[3]) || StudentSigmoid(StudentOutput(h0,10))>=max(.80,StudentT[4]))return 2;")
    s=sub(s,"    return false;\n}\n\n[numthreads(16,8,1)]",
r'''    return 0;
}
// 32 independent 2x2 cells per 16x8 group. One network evaluation
// per cell, on its strongest actual native pixel, not a resized frame.
// All lanes participate in the barrier, including partial edge groups.
groupshared uint maskClass[32];
groupshared float maskLuma[32];
groupshared float2 maskFlow[32];
float CandidateScore(int2 p){
    int2 lim=int2(w-1,h-1);
    float c=gcur.Load(int3(p,0)),a=gprev.Load(int3(p,0));
    float e=max(abs(c-gcur.Load(int3(clamp(p+int2(1,0),0,lim),0))),
                abs(c-gcur.Load(int3(clamp(p+int2(0,1),0,lim),0))));
    // Favor stationary fine edges, while preserving the option of
    // viewmodel inference on moving lower-screen content.
    return e+(.12*(1-saturate(abs(c-a)*12)));
}
[numthreads(16,8,1)]''')
    s=sub(s,"void Convert(uint3 id:SV_DispatchThreadID){\n if(id.x>=w||id.y>=h)return;",
r'''void Convert(uint3 id:SV_DispatchThreadID,uint3 tid:SV_GroupThreadID){
 const int2 nativeLimit=int2(w-1,h-1);
 const uint cell=(tid.y/2)*8+tid.x/2;
 if((tid.x&1)==0 && (tid.y&1)==0){
    uint cls=0;float luma=0;float2 vf=0;
    if(aiProfile>=0&&aiProfile<=2&&id.x<w&&id.y<h){
        int2 best=int2(id.xy);float score=CandidateScore(best);
        [unroll]for(uint k=1;k<4;++k){
            int2 p=clamp(int2(id.xy)+int2(k&1,k>>1),0,nativeLimit);
            float candidateScore=CandidateScore(p);
            if(candidateScore>score){best=p;score=candidateScore;}
        }
        // Cheap candidate rejection: do not spend neural work on flat,
        // unchanging blocks or broad low-detail scenery.
        if(score>.155){
            vf=StudentFlow(best);luma=gcur.Load(int3(best,0));
            cls=StudentProtect(best,vf);
        }
    }
    maskClass[cell]=cls;maskLuma[cell]=luma;maskFlow[cell]=vf;
 }
 GroupMemoryBarrierWithGroupSync();
 if(id.x>=w||id.y>=h)return;''')
    s=sub(s," weightOut[id.xy]=StudentProtect(int2(id.xy),v)?1.:max(StaticWeight(uv,v/float2(w,h)),smoothstep(.65,.95,confidence));",
r''' const float cur=gcur.Load(int3(id.xy,0)),old=gprev.Load(int3(id.xy,0));
 const float similarity=abs(cur-maskLuma[cell]);
 const uint cls=maskClass[cell];
 // A classified tile is not a hard rectangular mask. Require local
 // agreement at each native pixel before copying it exactly.
 const bool ui=(cls==1&&abs(cur-old)<.055&&similarity<.20);
 const bool model=(cls==2&&similarity<.09&&length(v-maskFlow[cell])<1.75);
 weightOut[id.xy]=(ui||model)?1.:max(StaticWeight(uv,v/float2(w,h)),smoothstep(.65,.95,confidence));''')
    return s
p=assets/"expand-protect-fused.hlsl";fused=protection(p.read_text(encoding="utf-8"));p.write_text(fused,encoding="utf-8")

# Perspective-aware differential of a pure camera rotation. It replaces
# only the old flat mouse correction; existing local motion stays intact.
# RGB-only external camera approximation: no engine depth/FOV access.
camera=r'''
        float2 camera=mouseDelta;
        [branch] if(regionPadding.x>.5 && any(mouseDelta!=0)){
            const float2 tanHalf=float2(.75*float(w)/h,.75);
            const float2 ray=(uv-.5)*2*tanHalf;
            const float ratio=outputSize.x*tanHalf.y/(outputSize.y*tanHalf.x);
            float2 extra=float2(mouseDelta.x*ray.x*ray.x+mouseDelta.y*ray.x*ray.y*ratio,
                                mouseDelta.y*ray.y*ray.y+mouseDelta.x*ray.x*ray.y/ratio)*.5;
            const float bound=.35*length(mouseDelta);
            extra*=min(1.,bound/max(length(extra),.0001));
            camera+=extra;
        }
        const float2 candidate=suv+(regional*trust-camera)/outputSize;'''
def shader(s):
    s=sub(s,"        const float2 candidate=suv+(regional*trust-mouseDelta)/outputSize;",camera)
    # Existing temporal HUD sample guard also recognizes hard AI source
    # protection. Prevent displaced UI pixels from leaking into world.
    s=sub(s,"hold=max(hold,previousHud.Load(int3(clamp(a+int2(x,y),int2(0,0),limit),0)));",
r'''{
                        const int3 p=int3(clamp(a+int2(x,y),int2(0,0),limit),0);
                        hold=max(hold,max(previousHud.Load(p),cachedWeight.Load(p)>=1.?1.:0.));
                    }''')
    return s

def extrap(s):
    a=s.index('R"CONVERT(')+len('R"CONVERT(');b=s.index(')CONVERT";',a)
    chunks=[];chunk=""
    for line in fused.splitlines(keepends=True):
        if len(chunk)+len(line)>8000 and chunk:
            chunks.append(chunk);chunk=""
        while len(line)>8000:
            chunks.append(line[:8000]);line=line[8000:]
        chunk+=line
    if chunk:chunks.append(chunk)
    s=s[:a]+')CONVERT" R"CONVERT('.join(chunks)+s[b:]
    for delim in ("JFCOMPUTE","JFDIRECT"):
        a=s.index('R"'+delim+'(')+len('R"'+delim+'(');b=s.index(')'+delim+'";',a)
        s=s[:a]+shader(s[a:b])+s[b:]
    s=sub(s,"if(regional)for(unsigned i=0;i<24;++i)args.regionField[i]=regional[i];",
      "args.pad[0]=(jf::studentProfile==1)?1.f:0.f;\n        if(regional)for(unsigned i=0;i<24;++i)args.regionField[i]=regional[i];")
    return s
edit(root/"v117_extrapolation.h",extrap)
for name in ("warp-native-center.hlsl","warp-direct-cached.hlsl"):
    edit(assets/name,shader)

# Larger, independent actual-input correction budget. Never predict
# future mouse counts; keep existing matching real-pair calibration.
edit(root/"jf_mouse_frames.h",lambda s:sub(s,"inline bool mouseFrames=true;",
      "inline bool mouseFrames=true;\ninline unsigned smoothMouseCap=48;"))
def main(s):
    a='    jf::mouseFrames=GetPrivateProfileIntW(L"MouseFrames",L"enabled",1,mouseIni.c_str())!=0;'
    s=sub(s,a,a+'\n    jf::smoothMouseCap=std::min<UINT>(128,GetPrivateProfileIntW(L"MouseFrames",L"camera_cap_at_1080",48,mouseIni.c_str()));')
    s=sub(s,"embedded=jf::CameraCorrection(mx,my,bx,by,alpha,float(jf::maxWarpPixels)*float(d.height)/1080.f);",
      "embedded=jf::CameraCorrection(mx,my,bx,by,alpha,float(jf::smoothMouseCap)*float(d.height)/1080.f);")
    return s
edit(root/"main.cpp",main)
edit(Path("fg/FrameWarp.ini"),lambda s:sub(s,"[MouseFrames]\n","[MouseFrames]\n; Independent actual-input correction cap (0 disables cap).\ncamera_cap_at_1080=48\n"))
# Verify the per-cell map covers all 128 lanes and never exceeds 32 cells.
# The actual compiled shaders are checked by the inherited Windows workflow.
def cell_test():
    groups={}
    for y in range(8):
        for x in range(16):
            i=(y//2)*8+x//2;groups.setdefault(i,[]).append((x,y))
    assert len(groups)==32
    assert all(len(v)==4 and sum(x%2==0 and y%2==0 for x,y in v)==1 for v in groups.values())
    assert "GroupMemoryBarrierWithGroupSync();\n if(id.x>=w||id.y>=h)return;" in fused
    assert fused.count("cls=StudentProtect(best,vf);")==1
cell_test()
print("Smooth native AI: 2x2 sparse per-pair classifier, stricter per-pixel hard masks, bounded perspective mouse correction, no LateWarp.")
