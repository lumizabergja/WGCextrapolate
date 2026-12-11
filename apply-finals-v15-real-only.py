from pathlib import Path
import re
root=Path("fg/source")
def one(s,a,b):
    if s.count(a)!=1: raise RuntimeError("V15 anchor: "+a[:160]+" count="+str(s.count(a)))
    return s.replace(a,b,1)
def edit(p,f):
    p.write_text(f(p.read_text(encoding="utf-8")),encoding="utf-8")
def remove_block(s,start):
    # Remove a complete C++ block with a unique opening anchor.
    assert s.count(start)==1,start
    a=s.index(start)
    b=s.index("{",a)
    depth=0
    for i in range(b,len(s)):
        if s[i]=="{":depth+=1
        elif s[i]=="}":
            depth-=1
            if depth==0:return s[:a]+s[i+1:]
    raise RuntimeError("unclosed block "+start)

# Real-frame-only eligibility, independent from the multiplier.
edit(root/"v133_pacing.h",lambda s:one(s,
    "constexpr bool ShouldWarp(bool freshCapture) const { return lateWarp && (freshCapture || GeneratesFrames()); }",
    "constexpr bool ShouldWarp(bool freshCapture) const { return lateWarp && freshCapture; }"))
def main(s):
    s=one(s,"bool learned=MousePredict(latestTime,lateNow.QuadPart,sx,sy);",
          "bool learned=real&&MousePredict(latestTime,lateNow.QuadPart,sx,sy);")
    s=one(s,"MouseCapturePose(latestTime,float(d.width),float(d.height),tx,ty,captureYaw,capturePitch);",
          "if(real)MouseCapturePose(latestTime,float(d.width),float(d.height),tx,ty,captureYaw,capturePitch);")
    s=one(s,"const bool allowWarp=presentation.ShouldWarp(real)&&learned&&jfFlow>=0;",
          "const bool allowWarp=real&&presentation.ShouldWarp(real)&&learned&&jfFlow>=0;")
    s=one(s,'jf::additiveDepthProtection=GetPrivateProfileIntW(L"LateWarp",L"v7_additive_depth",1,mouseIni.c_str())!=0;',
          "jf::additiveDepthProtection=false;")
    return s
edit(root/"main.cpp",main)

# Raw-input thread continuously integrates both button-class count
# histories. Every packet publishes a cumulative input-space camera
# basis with its timestamp. At the render deadline two binary searches
# and two coherent snapshots suffice: no per-frame scan of mouse reports.
# Gains stay frozen per source anchor as before; late multiplication
# converts the already accumulated input to camera displacement.
def ring(s):
    s=one(s,"std::atomic<bool> held{false};",
          "std::atomic<bool> held{false};\n        std::array<std::atomic<long long>,4> cumulative{};")
    s=one(s,"std::atomic<std::uint64_t> end_{0},floor_{0};",
          "std::atomic<std::uint64_t> end_{0},floor_{0};\n    std::array<long long,4> totals_{}; // single producer only, never reset by Clear")
    s=one(s,"p.seq.store(n+1);end_.store(n+1,std::memory_order_release);",
          """const unsigned k=s.held?2u:0u;
        totals_[k]+=s.dx;totals_[k+1]+=s.dy;
        for(unsigned j=0;j<4;++j)p.cumulative[j].store(totals_[j]);
        p.seq.store(n+1);end_.store(n+1,std::memory_order_release);""")
    s=one(s,"        return p.seq.load()==n+1;\n    }\n};",r"""        return p.seq.load()==n+1;
    }
    bool Prefix(std::uint64_t n,RawSample& s,std::array<long long,4>& c)const noexcept{
        const auto& p=slots_[n%Capacity];
        if(p.seq.load()!=n+1)return false;
        s={p.t.load(),p.dx.load(),p.dy.load(),p.held.load()};
        for(unsigned j=0;j<4;++j)c[j]=p.cumulative[j].load();
        return p.seq.load()==n+1;
    }
    bool Range(long long a,long long b,double (&c)[2][2],View view)const noexcept{
        c[0][0]=c[0][1]=c[1][0]=c[1][1]=0.;
        if(b<=a||view.begin==view.end)return true;
        auto upper=[&](long long t,std::uint64_t& out){
            auto lo=view.begin,hi=view.end;RawSample sample{};
            while(lo<hi){
                const auto m=lo+(hi-lo)/2;
                if(!Read(m,sample))return false;
                if(sample.t<=t)lo=m+1;else hi=m;
            }
            out=lo;return true;
        };
        std::uint64_t first=0,last=0;
        if(!upper(a,first)||!upper(b,last))return false;
        if(first>=last)return true;
        RawSample f{},l{};std::array<long long,4> left{},right{};
        if(!Prefix(first,f,left)||!Prefix(last-1,l,right))return false;
        // Subtract the prefix BEFORE the first included report.
        const unsigned k=f.held?2u:0u;
        left[k]-=f.dx;left[k+1]-=f.dy;
        for(unsigned j=0;j<4;++j)c[j/2][j%2]=double(right[j]-left[j]);
        return true;
    }
};""")
    return s
edit(root/"jf_atomic_mouse_ring.h",ring)
def mouse(s):
    a=s.index("bool Sum(LONGLONG a,LONGLONG b,double c[2][2],jf::RawRing<kRing>::View view){")
    b=s.index("\nbool Sum(LONGLONG a,LONGLONG b,double c[2][2])",a)
    s=s[:a]+r"""bool Sum(LONGLONG a,LONGLONG b,double c[2][2],jf::RawRing<kRing>::View view){
    double totals[2][2]{};
    if(!ring.Range(a,b,totals,view))return false;
    for(unsigned k=0;k<2;++k)for(unsigned j=0;j<2;++j)c[k][j]=totals[k][j];
    return true;
}"""+s[b:]
    # A fit publication can arrive while the first frame of an anchor
    # is being prepared. Adopt it only if the anchor has no valid fit.
    s=one(s,"if(anchor!=t_frame||epoch!=fitEpoch){",
          "if(anchor!=t_frame||epoch!=fitEpoch||(!anchorFit[0].ok&&!anchorFit[1].ok)){")
    return s
edit(root/"jf_mouse.cpp",mouse)

# Completely eliminate the AI model, depth compute and depth-dependent
# protection from the executable. Keep the original native constant
# depth resource, initialized by the NGX wrapper to .9995.
def compositor(s):
    for h in ["jf_ai_depth.h","jf_v10_protection.h","jf_v13_protection.h"]:
        s=one(s,'#include "'+h+'"\n',"")
    s=one(s,"jf::Compute finalsDepth_,finalsMotion_;UltraMetricDepth aiDepth_;UINT depthMode_=0;jf::Compute depthProtection_;bool depthProtectionReady_=false;",
          "jf::Compute finalsMotion_;")
    a=s.index("        wchar_t exe[MAX_PATH]{};GetModuleFileNameW(nullptr,exe,MAX_PATH);")
    b=s.index("        if(depthMode_!=0)finalsDepth_.Init",a)
    s=s[:a]+s[b:]
    s=one(s,"        if(depthMode_!=0)finalsDepth_.Init(dev,jf::finalsDepth,13,2);\n","")
    s=one(s,"            if(depthMode_!=0)finalsDepth_.Bind(dev,i,i?flow1:flow0,native_.Depth());\n","")
    a=s.index("        depthProtectionReady_=")
    b=s.index("\n",s.index("        }",a))+1
    s=s[:a]+s[b:]
    s=one(s,"            if(depthProtectionReady_)depthProtection_.Bind(dev,i,i?flow1:flow0,mask_[i].Get(),i?hud1:hud0,native_.Depth(),aiDepth_.Validity());\n","")
    s=one(s,"aiDepth_.Reset();","")
    s=one(s,"        if(fresh&&real&&captureTime>0&&aiDepth_.Active())\n            aiDepth_.Capture(l,input,fence,signal,captureTime,anchorX,anchorY,Read);","")
    s=one(s,"const bool evaluate = fresh && allowWarp;","const bool evaluate = fresh && real && allowWarp;")
    s=one(s,"const bool measure=costReadback_!=nullptr&&fresh&&allowWarp;","const bool measure=costReadback_!=nullptr&&fresh&&real&&allowWarp;")
    s=one(s,"if((jf::protectionMode==3||(jf::protectionMode==4&&depthProtectionReady_))||maskGeneration_[flowIndex]",
          "if(maskGeneration_[flowIndex]")
    s=one(s,"UINT mw,mh,mode;float cx,cy;UINT depthMode;} geo{","UINT mw,mh,mode;} geo{")
    s=one(s,"maskW_,maskH_,jf::protectionMode,cameraX,cameraY,depthMode_};",
          "maskW_,maskH_,jf::protectionMode};")
    s=one(s,"static_assert(sizeof(geo)==13*sizeof(float));","static_assert(sizeof(geo)==10*sizeof(float));")
    a=s.index("                bool depthApplied=false;")
    b=s.index("                Barrier(l,native_.Motion(),npsr,D3D12_RESOURCE_STATE_UNORDERED_ACCESS);",a)
    s=s[:a]+s[b:]
    # No synthetic registration can mutate native camera history.
    s=one(s,"native_.Evaluate(l,ngxColor,mask,p.dx,p.dy,p.tanX,p.tanY,anchorX,anchorY,real);",
          "native_.Evaluate(l,ngxColor,mask,p.dx,p.dy,p.tanX,p.tanY,anchorX,anchorY,true);")
    assert not any(x in s for x in ["aiDepth_","depthProtection_","depthProtectionReady_","depthMode_","finalsDepth_"]), "remaining depth inference dependency"
    return s
edit(root/"v130_protected_warp.h",compositor)
edit(Path("fg/build-v64.cmd"),lambda s:one(one(s,' /I "..\\ai-runtime\\include"',''),' "..\\ai-runtime\\onnxruntime.lib"',''))
# Keep the V13/V7 continuous masks and color history in the FG path.
# The AI-related toggle has no effect and is removed from the INI.
def ini(s):
    a=s.index("; Depth mode: 0 = pure flat")
    b=s.index("ai_depth=1",a)+len("ai_depth=1")
    s=s[:a]+"; Native LateWarp uses a fixed uniform .9995 depth texture. No AI depth model.\n; Warp is evaluated only for freshly captured real frames."+s[b:]
    s=one(s,"; 0 = keep only original V7 mask in mode 4.\nv7_additive_depth=1",
          "; Mode 4 retains V7 protection and guarded color history; depth addition removed.")
    s=one(s,"; V12 temporal AI depth and bounded foreground history. 0 = V11 behavior.\ntemporal_geometry=1",
          "; Temporal foreground tracking for legacy mode 3 only.\ntemporal_geometry=1")
    return s
edit(Path("fg/FrameWarp.ini"),ini)
edit(Path("fg/tests/v133_pacing.cpp"),lambda s:one(s,
    "assert(mode.ShouldWarp(false)==(multiplier != 1 && warp));","assert(!mode.ShouldWarp(false));"))
edit(Path("fg/tests/jf_finals_pose.cpp"),lambda s:one(s,
    "dynamic.ShouldWarp(true)&&dynamic.ShouldWarp(false)","dynamic.ShouldWarp(true)&&!dynamic.ShouldWarp(false)"))
edit(Path("fg/tests/jf_final_ram.cpp"),lambda s:one(s,
    " r.Clear();assert(r.Snapshot().begin==r.Snapshot().end);",
    """ double c[2][2]{};
 assert(r.Range(3,11,c,v));assert(c[0][0]==28&&c[0][1]==-28&&c[1][0]==32&&c[1][1]==-32);
 assert(r.Range(6,9,c,v));assert(c[0][0]==8&&c[1][0]==16);
 assert(r.Range(9,9,c,v));assert(c[0][0]==0&&c[1][0]==0);
 r.Clear();assert(r.Snapshot().begin==r.Snapshot().end);
 r.Push({12,3,-7,false});r.Push({13,4,5,true});
 assert(r.Range(0,13,c,r.Snapshot()));assert(c[0][0]==3&&c[0][1]==-7&&c[1][0]==4&&c[1][1]==5);"""))
s=(root/"justflow-native-latewarp.h").read_text(encoding="utf-8")
assert "float farDepth=.9995f;" in s and 'p->Set("Latewarp.DepthInverted",0u)' in s
print("V15 real-only native Warp, independent input prefix integration, unchanged generated color, V7 mask, constant depth and no AI linkage.")
