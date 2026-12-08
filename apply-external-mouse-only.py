from pathlib import Path
import re

p = Path("fg/source/main.cpp")
s = p.read_text(encoding="utf-8")
def replace(old, new):
    global s
    if s.count(old) != 1:
        raise RuntimeError("Missing unique source anchor: " + old)
    s = s.replace(old, new)

replace("bool v130WarpEnabled_=false;", "static constexpr bool v130WarpEnabled_=false;")
replace("v130WarpEnabled_=warp!=0;", "")
replace("v130WarpEnabled_=SendDlgItemMessageW(control_,IDC_JF_LATEWARP,BM_GETCHECK,0,0)==BST_CHECKED;", "")
start = s.index('    auto late=CreateWindowW(L"BUTTON",L"NVIDIA LateWarp"')
end = s.index("BST_UNCHECKED,0);", start) + len("BST_UNCHECKED,0);")
s = s[:start] + s[end:]
s = re.sub(r'EnableWindow\(GetDlgItem\(control_,\s*IDC_JF_LATEWARP\),\s*(?:TRUE|FALSE)\);', '', s)
if 'L"NVIDIA LateWarp"' in s or 'v130WarpEnabled_=warp' in s:
    raise RuntimeError("Native LateWarp still selectable")
p.write_text(s, encoding="utf-8")

# Take both relative-input windows from one consistent publication snapshot.
root = p.parent
with (root / "jf_mouse.h").open("a") as file:
    file.write("\nbool MouseAnglesInput(LONGLONG previous, LONGLONG anchor, LONGLONG now, double (&counts)[4]);\n")
mouse = root / "jf_mouse.cpp"
code = mouse.read_text(encoding="utf-8")
code = code.replace("std::thread th; std::atomic<bool> running", "std::atomic<bool> rawReady{false};\nstd::thread th; std::atomic<bool> running")
code = code.replace('    Log("[mouse] raw input %s"', '    rawReady.store(ok);\n    Log("[mouse] raw input %s"')
code = code.replace('    if (wnd) DestroyWindow(wnd);', '    rawReady.store(false);\n    if (wnd) DestroyWindow(wnd);')
code += """
bool MouseAnglesInput(LONGLONG previous, LONGLONG anchor, LONGLONG now, double (&counts)[4])
{
    if (!rawReady.load() || previous <= 0 || previous >= anchor || anchor > now) return false;
    const auto samples = ring.Snapshot();
    double before[2][2], after[2][2];
    if (!Sum(previous,anchor,before,samples) || !Sum(anchor,now,after,samples)) return false;
    for (int axis=0; axis<2; ++axis) {
        counts[axis] = before[0][axis] + before[1][axis];
        counts[2+axis] = after[0][axis] + after[1][axis];
    }
    return true;
}
"""
mouse.write_text(code, encoding="utf-8")

header = root / "jf_direct_camera.h"
header.write_text("""#pragma once
#include <cmath>
namespace jf {
struct Rotation { float sy=0, cy=1, sp=0, cp=1; };
struct DirectCamera { float tanX=0, tanY=0; Rotation prior, current; };
inline Rotation MouseRotation(double dx, double dy, double yawGain, double pitchGain) {
    const double yaw=dx*yawGain, pitch=dy*pitchGain;
    return {float(std::sin(yaw)),float(std::cos(yaw)),float(std::sin(pitch)),float(std::cos(pitch))};
}
}
""", encoding="utf-8")

s = p.read_text(encoding="utf-8")
a = s.index("                    jf::MouseCorrection embedded{},remaining{};")
b = s.index("                    d.extrapolator.Draw(", a)
s = s[:a] + """                    jf::DirectCamera camera{};
                    if (jf::mouseFrames) {
                        LARGE_INTEGER nowInput{};
                        QueryPerformanceCounter(&nowInput);
                        double counts[4]{};
                        if (MouseAnglesInput(previousTime,latestTime,nowInput.QuadPart,counts)) {
                            constexpr double radians=0.017453292519943295;
                            const double yaw=gMouseSensitivity*gMouseYawDegreesPerCount*radians;
                            const double pitch=gMouseSensitivity*gMousePitchDegreesPerCount*radians;
                            camera.tanX=v130TanX; camera.tanY=v130TanY;
                            camera.prior=jf::MouseRotation(counts[0],counts[1],yaw,pitch);
                            camera.current=jf::MouseRotation(counts[2],counts[3],yaw,pitch);
                        }
                    }
""" + s[b:]
s = s.replace("embedded.x,embedded.y);","camera);").replace("specRemaining=remaining;specMouseApplied=mouseApplied;","")
# The direct predictor uses physical angles and no fit worker.
mouse_code = mouse.read_text(encoding="utf-8").replace("fitThread=std::thread(FitWorker);th = std::thread(Thread);", "th = std::thread(Thread);")
mouse.write_text(mouse_code,encoding="utf-8")
s = re.sub(r'                    if\(jfValid\[i\]\)MouseObserve\(jfT0\[i\].*?d\.sourceHeight\);', '', s, count=1, flags=re.S)
p.write_text(s,encoding="utf-8")

# Output-to-source projection. Optical flow describes backward motion from
# current to previous. Remove that interval's camera component before adding
# the independently observed rotation from the current capture to this draw.
def shader(source):
    source = source.replace("float2 mouseDelta; };", """float2 tanHalfFov; float4 priorRot; float4 currentRot; };
float2 cameraSample(float2 uv, float4 rotation) {
    float2 ray=(2.0*uv-1.0)*tanHalfFov;
    float y=rotation.w*ray.y+rotation.z;
    float z=rotation.w-rotation.z*ray.y;
    float x=rotation.y*ray.x+rotation.x*z;
    float depth=rotation.y*z-rotation.x*ray.x;
    return 0.5+0.5*float2(x,y)/(max(depth,0.001)*tanHalfFov);
}""")
    return source.replace("if(any(mouseDelta!=0)){", "if(tanHalfFov.x>0 && any(float4(priorRot.xz,currentRot.xz)!=0)){").replace("const float2 candidate=suv-mouseDelta/outputSize;", "const float2 candidate=cameraSample(uv,currentRot)+t*(duv-(cameraSample(uv,priorRot)-uv));")
for path in [root / "v117_extrapolation.h", *(Path("fg/justflow-original")/n for n in ["warp-direct-cached.hlsl","warp-native-center.hlsl"])]:
    code = shader(path.read_text(encoding="utf-8"))
    if path.suffix==".h":
        code = '#include "jf_direct_camera.h"\n'+code
        code = code.replace("Num32BitValues=16","Num32BitValues=24").replace("Constants(1,16,&args","Constants(1,24,&args")
        code = code.replace("float mouseX=0.f,float mouseY=0.f","jf::DirectCamera camera={}").replace("float mouseX,mouseY;","jf::DirectCamera camera;").replace("sizeof(Constants)==64","sizeof(Constants)==96").replace(",mouseX,mouseY};",",camera};")
    path.write_text(code,encoding="utf-8")

test = Path("fg/tests/jf_mouse_frames.cpp")
math_test = """
    static_assert(sizeof(jf::DirectCamera)==40);
    const double gain=1.5*0.022*3.141592653589793/180.0;
    const auto right=jf::MouseRotation(100,0,gain,gain);
    const auto left=jf::MouseRotation(-100,0,gain,gain);
    const auto down=jf::MouseRotation(0,100,gain,gain);
    assert(right.sy>0 && left.sy<0 && down.sp>0);
    assert(std::abs(right.sy+left.sy)<1e-6 && right.sp==0 && down.sy==0);
    assert(std::abs(right.sy/right.cy-std::tan(100*gain))<1e-6);
    const auto rest=jf::MouseRotation(0,0,gain,gain);
    assert(rest.cy==1 && rest.cp==1 && rest.sy==0 && rest.sp==0);
"""
test.write_text('#include "../source/jf_direct_camera.h"\n'+test.read_text().replace("int main(){","int main(){"+math_test))


# All-frame external analytical reprojection. Use the existing fenced final
# compositor and spare-slot scheduler, but do not create or evaluate NGX
# LateWarp. The speculative predictor remains pure optical flow; the final
# pass replaces its estimated camera pose with the latest observed mouse pose.
main = p.read_text(encoding="utf-8")
def one(s,a,b):
    if s.count(a)!=1: raise RuntimeError("Async reprojection anchor: "+a[:100])
    return s.replace(a,b,1)

main=one(main,"static constexpr bool v130WarpEnabled_=false;","static constexpr bool v130WarpEnabled_=true; // custom analytic final compositor")
main=one(main,'JustFlow native NGX LateWarp ON: real and generated images; estimated residual camera pose.',
    'External analytic reprojection: read-only mouse; real and extrapolated images; no NGX LateWarp.')
# The final submission owns mouse correction. Do not bake it into the
# speculative source and then correct it again.
a=main.index("                    jf::DirectCamera camera{};")
b=main.index("                    d.extrapolator.Draw(",a)
main=main[:a]+"                    jf::DirectCamera camera{}; // pure world prediction; final pose is late-latched\n"+main[b:]
a=main.index("                    float sx=0.f,sy=0.f;",main.index("                    jfPoll();"))
b=main.index("                    const float hx=0.f,hy=0.f;",a)
main=main[:a]+r'''                    // Late latch from the same physical input snapshot, immediately
                    // before the final compositor is recorded. No predicted mouse
                    // reports and no injection into the game.
                    double counts[4]{};
                    const double ageMs=1000.*double(std::max<LONGLONG>(0,lateNow.QuadPart-latestTime))/double(freq);
                    const bool fresh=jf::mouseFrames && ageMs<=50. &&
                        MouseAnglesInput(previousTime,latestTime,lateNow.QuadPart,counts);
                    constexpr double rad=.017453292519943295;
                    const double gainX=gMouseSensitivity*gMouseYawDegreesPerCount*rad;
                    const double gainY=gMouseSensitivity*gMousePitchDegreesPerCount*rad;
                    const float tx=v130TanX,ty=v130TanY;
                    const double oldAlpha=real?0.:double(v130CacheAlpha);
                    const float cap=float(jf::maxWarpPixels)*float(d.height)/1080.f;
                    const auto delta=fresh?jf::ResidualAngles(counts,gainX,gainY,oldAlpha,
                        tx,ty,float(d.width),float(d.height),cap):jf::Angles{};
                    const bool doWarp=delta.x!=0.f||delta.y!=0.f;
                    // A mask must describe this exact real frame, not an older
                    // anchor. Avoid stale resource reads and never stall on OFA.
                    if(jfFlow>=0 && jfT1[jfFlow]!=latestTime)jfFlow=-1;
                    V130ProtectedWarp::Params wp{
                        delta.x,delta.y,
                        jfFlow>=0?jfMedianX[jfFlow]:0.f,jfFlow>=0?jfMedianY[jfFlow]:0.f,
                        tx,ty,jfFlow>=0?1.f:0.f,real?0.f:1.f,
                        1.f/d.width,1.f/d.height,0.f,0.f,
                        float(std::max(0,jfFlow)),0.f,0.f,0.f};
'''+main[b:]
# Raise the extreme-shift bound for ordinary CS2 flicks; keep it configurable.
main=one(main,'L"max_warp_pixels_at_1080",24,','L"max_warp_pixels_at_1080",96,')
p.write_text(main,encoding="utf-8")

# Uniform CPU calculation; no inference, no waits, no fabricated input.
with header.open("a",encoding="utf-8") as f:
    f.write(r'''
namespace jf {
struct Angles {float x=0,y=0;};
inline Angles ResidualAngles(const double (&c)[4],double gx,double gy,double alpha,
                            double tx,double ty,double w,double h,double cap) {
    if(!std::isfinite(gx)||!std::isfinite(gy)||!std::isfinite(alpha)||
       !std::isfinite(tx)||!std::isfinite(ty)||!std::isfinite(w)||!std::isfinite(h)||
       !std::isfinite(cap)||tx<=0||ty<=0||w<=0||h<=0||alpha<0||alpha>1||cap<0)return {};
    for(double x:c)if(!std::isfinite(x))return {};
    double x=(c[2]-alpha*c[0])*gx, y=(c[3]-alpha*c[1])*gy;
    // RGB-only extrapolation has no overscan. Guard extreme angles even
    // when the configurable pixel cap is disabled.
    double angle=std::hypot(x,y);
    if(!std::isfinite(angle))return {};
    constexpr double maxAngle=.35;
    if(angle>maxAngle){x*=maxAngle/angle;y*=maxAngle/angle;}
    const double px=std::hypot(x*w/(2*tx),y*h/(2*ty));
    if(!std::isfinite(px)||px<.05)return {};
    if(cap>0&&px>cap){x*=cap/px;y*=cap/px;}
    return {float(x),float(y)};
}
}
''')

comp=root/"v130_protected_warp.h"
cs=comp.read_text(encoding="utf-8")
cs=one(cs,"native_.Init(dev,queue,w_,h_,workW_,workH_);","// No native NGX feature creation: analytic reprojection only.")
# Keep the immutable descriptor table layout but use an already-owned color
# resource in the now-unused t5 slot. No null-resource dereference.
cs=one(cs,"mask_[1-i].Get(),native_.Output()};","mask_[1-i].Get(),cache_.Get()};")
a=cs.index("            ID3D12Resource* ngxColor=input;")
b=cs.index("            // Same UI rectangles",a)
cs=cs[:a]+r'''            // The current input and masks are already in the readable
            // state except a newly generated mask. No NGX evaluate, no
            // world-only scratch dispatch, no extra GPU wait.
            if(mask)Barrier(l,mask,npsr,Read);
            p.keyR=mask?(UINT(p.keyR)==index_?1.f:2.f):0.f;
            p.historyX=sinf(p.dx);p.historyY=cosf(p.dx);
            p.realDx=sinf(p.dy);p.realDy=cosf(p.dy);
            Barrier(l,back,D3D12_RESOURCE_STATE_PRESENT,D3D12_RESOURCE_STATE_RENDER_TARGET);
            draw(nativeComposite_.Get(),(cacheIsReal_?4:0)+index_,target);
            Barrier(l,back,D3D12_RESOURCE_STATE_RENDER_TARGET,D3D12_RESOURCE_STATE_PRESENT);
'''+cs[b:]
# Exact projection in normalized SOURCE coordinates (stretched 4:3 is
# represented by the configured FOV, not the monitor's physical aspect).
cs=one(cs,"return .5+float2(q.x/tanHalf.x,-q.y/tanHalf.y)*(.5/max(q.z,.001));",
    "if(q.z<=.001)return float2(-2,-2);\n    return .5+float2(q.x/tanHalf.x,-q.y/tanHalf.y)*(.5/q.z);")
a=cs.index("    const float4 ngx=nativeWarp.Load(")
b=cs.index("    // Feather the outer disocclusion edge",a)
cs=cs[:a]+"    float4 outColor=ref; // one color sample, no NGX image or neural pass\n"+cs[b:]
cs=one(cs,"saturate(min(edge.x,edge.y)*.5)","smoothstep(0.0,6.0,min(edge.x,edge.y))")
if "native_.Evaluate(" in cs or "native_.Init(" in cs or "native_.Output()" in cs:
    raise RuntimeError("Unexpected native LateWarp dependency in final compositor")
comp.write_text(cs,encoding="utf-8")

ini=Path("fg/FrameWarp.ini")
ini.write_text(ini.read_text(encoding="utf-8").replace(
    "; 24 pixels at 1080p, scaled by output height. 0 disables cap.\nmax_warp_pixels_at_1080=24",
    "; 96 pixels at 1080p, scaled by output height. 0 disables pixel cap.\nmax_warp_pixels_at_1080=96"),encoding="utf-8")
test.write_text(one(test.read_text(encoding="utf-8"),"    static_assert(sizeof(jf::DirectCamera)==40);",r'''
    static_assert(sizeof(jf::DirectCamera)==40);
    {
        double c[4]={100,50,50,25};
        auto d=jf::ResidualAngles(c,.001,.001,.5,1.,.75,1440,1080,96);
        assert(d.x==0 && d.y==0); // already predicted camera; no double motion
        d=jf::ResidualAngles(c,.001,.001,0,1.,.75,1440,1080,96);
        assert(std::abs(d.x-.05f)<1e-6 && std::abs(d.y-.025f)<1e-6);
        c[2]=0;c[3]=0;
        d=jf::ResidualAngles(c,.001,.001,.5,1.,.75,1440,1080,96);
        assert(d.x<0&&d.y<0); // mouse stopped: cancel stale extrapolated rotation
        c[2]=100000;c[3]=100000;
        d=jf::ResidualAngles(c,.001,.001,0,1.,.75,1440,1080,96);
        assert(std::hypot(d.x*720,d.y*720)<=96.001);
        d=jf::ResidualAngles(c,.001,.001,0,0,.75,1440,1080,96);
        assert(d.x==0&&d.y==0);
    }
'''),encoding="utf-8")
print("Custom all-frame asynchronous reprojection: final input latch, real + extrapolated + spare slots, no NGX LateWarp, existing protection and bounded edges.")


# 1 ms internal latency target: no per-report scan on the render thread.
# Each raw packet carries cumulative displacement, published with the
# existing atomic sequence. Three timestamp queries replace two walks.
ringfile=root/"jf_atomic_mouse_ring.h"
rs=ringfile.read_text(encoding="utf-8")
rs=one(rs,"std::atomic<int> dx{0},dy{0};","std::atomic<int> dx{0},dy{0};\n        std::atomic<long long> totalX{0},totalY{0};")
rs=one(rs,"std::atomic<std::uint64_t> end_{0},floor_{0};","std::atomic<std::uint64_t> end_{0},floor_{0};\n    long long totalX_=0,totalY_=0; // single producer only")
rs=one(rs,"struct View{std::uint64_t begin,end;};","struct View{std::uint64_t begin,end;bool truncated=false;};\n    struct Prefix{long long x=0,y=0;};")
rs=one(rs,"p.seq.store(n+1);end_.store(n+1,std::memory_order_release);",
    "totalX_+=s.dx;totalY_+=s.dy;\n        p.totalX.store(totalX_);p.totalY.store(totalY_);\n        p.seq.store(n+1);end_.store(n+1,std::memory_order_release);")
rs=one(rs,"return {std::min(e,std::max(floor_.load(std::memory_order_acquire),e>Capacity?e-Capacity:0)),e};",
    "const auto floor=std::min(e,floor_.load(std::memory_order_acquire));\n        const auto earliest=e>Capacity?e-Capacity:0;\n        return {std::max(floor,earliest),e,earliest>floor};")
rs=one(rs,"    void Clear() noexcept",r'''    // Prefix sums use the same frozen view for all three boundaries.
    bool ReadPrefix(std::uint64_t n,RawSample& s,Prefix& total)const noexcept {
        const auto& p=slots_[n%Capacity];
        if(p.seq.load()!=n+1)return false;
        s={p.t.load(),p.dx.load(),p.dy.load(),p.held.load()};
        total={p.totalX.load(),p.totalY.load()};
        return p.seq.load()==n+1;
    }
    bool PrefixAt(long long t,View view,Prefix& total)const noexcept {
        total={};
        if(view.begin==view.end)return true;
        auto lo=view.begin,hi=view.end;
        RawSample s{};
        // Late-latching almost always asks for the newest available report.
        // Bypass the binary search if the newest timestamp is already <= t.
        if(!ReadPrefix(view.end-1,s,total))return false;
        if(s.t<=t)return true;
        while(lo<hi){
            const auto mid=lo+(hi-lo)/2;
            if(!Read(mid,s))return false;
            if(s.t<=t)lo=mid+1;else hi=mid;
        }
        if(lo>view.begin)return ReadPrefix(lo-1,s,total);
        if(!ReadPrefix(view.begin,s,total))return false;
        // If the ring wrapped, an older interval cannot be reconstructed.
        // Decline it rather than silently inventing missing input.
        if(view.truncated && t<s.t)return false;
        total.x-=s.dx;total.y-=s.dy;
        return true;
    }
    void Clear() noexcept''')
ringfile.write_text(rs,encoding="utf-8")
mousecode=mouse.read_text(encoding="utf-8")
a=mousecode.index("    const auto samples = ring.Snapshot();",mousecode.index("bool MouseAnglesInput("))
b=mousecode.index("\n    return true;",a)
mousecode=mousecode[:a]+r'''    // Bounded retry only on a concurrent ring overwrite. No locks,
    // allocations, mouse prediction, or wait for another report.
    for(unsigned retry=0;retry<2;++retry){
        const auto view=ring.Snapshot();
        jf::RawRing<kRing>::Prefix p0{},p1{},p2{};
        if(!ring.PrefixAt(previous,view,p0)||!ring.PrefixAt(anchor,view,p1)||
           !ring.PrefixAt(now,view,p2))continue;
        counts[0]=double(p1.x-p0.x);counts[1]=double(p1.y-p0.y);
        counts[2]=double(p2.x-p1.x);counts[3]=double(p2.y-p1.y);
        return true;
    }
    return false;'''+mousecode[b+len("\n    return true;"):]
# Give the tiny raw input worker precedence over normal prediction work;
# never use realtime priority or change the mouse's actual USB polling.
mousecode=one(mousecode,"SetThreadPriority(GetCurrentThread(),THREAD_PRIORITY_ABOVE_NORMAL);",
    "SetThreadPriority(GetCurrentThread(),THREAD_PRIORITY_HIGHEST);")
mouse.write_text(mousecode,encoding="utf-8")

# Move the late sample inside the compositor, after allocator acquisition
# and source-cache command recording. The callback is statically typed
# (no std::function, no heap allocation) and is called exactly once.
main=p.read_text(encoding="utf-8")
a=main.index("                    double counts[4]{};",main.index("// Late latch from the same physical input snapshot"))
b=main.index("                    const float hx=0.f,hy=0.f;",a)
main=main[:a]+r'''                    bool doWarp=false;
                    if(jfFlow>=0 && jfT1[jfFlow]!=latestTime)jfFlow=-1;
                    const float tx=v130TanX,ty=v130TanY;
                    V130ProtectedWarp::Params wp{
                        0.f,0.f,
                        jfFlow>=0?jfMedianX[jfFlow]:0.f,jfFlow>=0?jfMedianY[jfFlow]:0.f,
                        tx,ty,jfFlow>=0?1.f:0.f,real?0.f:1.f,
                        1.f/d.width,1.f/d.height,0.f,0.f,
                        float(std::max(0,jfFlow)),0.f,0.f,0.f};
                    auto latchInput=[&](V130ProtectedWarp::Params& params){
                        LARGE_INTEGER inputNow{};QueryPerformanceCounter(&inputNow);
                        double counts[4]{};
                        const double ageMs=1000.*double(std::max<LONGLONG>(0,inputNow.QuadPart-latestTime))/double(freq);
                        const bool fresh=jf::mouseFrames && ageMs<=50. &&
                            MouseAnglesInput(previousTime,latestTime,inputNow.QuadPart,counts);
                        constexpr double rad=.017453292519943295;
                        const auto delta=fresh?jf::ResidualAngles(counts,
                            gMouseSensitivity*gMouseYawDegreesPerCount*rad,
                            gMouseSensitivity*gMousePitchDegreesPerCount*rad,
                            real?0.:double(v130CacheAlpha),tx,ty,float(d.width),float(d.height),
                            float(jf::maxWarpPixels)*float(d.height)/1080.f):jf::Angles{};
                        params.dx=delta.x;params.dy=delta.y;
                        doWarp=delta.x!=0.f||delta.y!=0.f;
                    };
'''+main[b:]
# Only modify the actual compositor call, not another fence comparison.
a=main.index("d.v130Warp.Submit(")
b=main.index(");",a)
main=main[:b]+",latchInput"+main[b:]
# No auxiliary iGPU workload for camera pose. Existing RAM/world-motion
# predictor and GPU optical flow are unchanged.
main=one(main,"jf::IntelPredict intelPredict(v130WarpEnabled_);","jf::IntelPredict intelPredict(false);")
p.write_text(main,encoding="utf-8")

cs=comp.read_text(encoding="utf-8")
cs=one(cs,"void Submit(ID3D12CommandQueue* queue,","template<class Latch> void Submit(ID3D12CommandQueue* queue,")
cs=one(cs,"UINT64 maskGeneration,bool temporalHudReady){","UINT64 maskGeneration,bool temporalHudReady,Latch&& latch){")
cs=one(cs,"const bool measure=costReadback_!=nullptr&&(p.dx!=0.f||p.dy!=0.f);",
    "const bool measure=costReadback_!=nullptr; // include cache and final-pass cost")
cs=one(cs,"        if(real)haveReal_=true;\n        // The last unwarped real image",
    "        if(real)haveReal_=true;\n        latch(p); // latest physical input, after source preparation\n        // The last unwarped real image")
comp.write_text(cs,encoding="utf-8")

# Validate the exact new prefix path, including no-motion intervals,
# reversal, duplicate timestamps, ring wrap and clear.
rt=Path("fg/tests/jf_final_ram.cpp")
rt.write_text(one(rt.read_text(encoding="utf-8")," jf::RawRing<8> r;",r'''
 {
  jf::RawRing<4> p;
  using R=jf::RawRing<4>;
  R::Prefix a{},b{},c{};
  p.Push({10,4,-2,false});p.Push({11,-1,3,false});p.Push({11,2,1,true});
  auto v=p.Snapshot();
  assert(p.PrefixAt(9,v,a)&&a.x==0&&a.y==0);
  assert(p.PrefixAt(10,v,b)&&b.x==4&&b.y==-2);
  assert(p.PrefixAt(12,v,c)&&c.x==5&&c.y==2);
  assert(p.PrefixAt(11,v,b)&&b.x==5&&b.y==2);
  p.Push({12,1,0,false});p.Push({13,1,0,false});v=p.Snapshot();
  assert(v.truncated&&!p.PrefixAt(10,v,a));
  assert(p.PrefixAt(11,v,b)&&b.x==5&&b.y==2);
  assert(p.PrefixAt(13,v,c)&&c.x-b.x==2);
  p.Clear();v=p.Snapshot();assert(p.PrefixAt(14,v,a)&&a.x==0);
  p.Push({15,-4,1,false});v=p.Snapshot();
  assert(p.PrefixAt(14,v,a)&&p.PrefixAt(15,v,b)&&b.x-a.x==-4&&b.y-a.y==1);
 }
 jf::RawRing<8> r;'''),encoding="utf-8")
print("1 ms internal target: cumulative lock-free input, latest-report fast path, compositor-local late latch, no auxiliary GPU contention. No mouse-to-photon guarantee.")


# UltraLatency: keep the existing single-credit DXGI swap chain, bound
# outstanding graphics work, and schedule against measured refresh phase
# only when DXGI reports stable fixed-refresh timing. Tearing/VRR is not
# treated as a stable vblank clock.
(root/"jf_ultra_pacing.h").write_text(r'''#pragma once
#include <algorithm>
#include <cstdint>
namespace jf {
using UltraTick=long long;
// Submission margin covers measured final GPU execution plus CPU recording
// overhead, a small timer guard, and no more than half of a display period.
inline UltraTick FinalLead(UltraTick period,UltraTick gpu,UltraTick cpu,UltraTick hz){
    if(period<=0||hz<=0)return 0;
    const auto ceiling=std::max<UltraTick>(1,period/2);
    const auto guard=std::max<UltraTick>(1,hz/10000);
    gpu=std::clamp(gpu,UltraTick(0),ceiling);
    cpu=std::clamp(cpu,UltraTick(0),ceiling);
    return std::clamp(gpu+cpu+guard, std::min(ceiling,std::max<UltraTick>(1,hz/5000)),ceiling);
}
// Next fixed-refresh deadline, with no catch-up burst and no waiting for
// an extra refresh just because the last submission was slightly early.
inline UltraTick PhaseDeadline(UltraTick last,UltraTick now,UltraTick phase,
                              UltraTick period,UltraTick step,UltraTick lead){
    if(period<=0||step<=0||phase<=0||now<phase)return 0;
    if(std::max(period,step)-std::min(period,step)>period/20)return 0;
    lead=std::clamp(lead,UltraTick(1),std::max<UltraTick>(1,period/2));
    const auto earliest=std::max(last+std::max<UltraTick>(1,step/2),
                                 now+std::max<UltraTick>(1,period/64));
    const auto target=earliest+lead;
    const auto delta=std::max<UltraTick>(0,target-phase);
    const auto n=delta/period+(delta%period!=0);
    return phase+n*period-lead;
}
}
''',encoding="utf-8")
main=p.read_text(encoding="utf-8")
main='#include "jf_ultra_pacing.h"\n'+main
# Try the supported HIGH priority graphics queue; if the driver denies
# creation, retry normal priority without dropping capture or protection.
main=one(main,"if(gV114HighPresentPriority && !frameWarpEnabled_) {",
    "if((gV114HighPresentPriority && !frameWarpEnabled_) || d.v117Extrapolate) {")
main=one(main,"    hr = d.device->CreateCommandQueue(&q, IID_PPV_ARGS(&d.queue));",
    r'''    hr = d.device->CreateCommandQueue(&q, IID_PPV_ARGS(&d.queue));
    if(FAILED(hr)&&q.Priority==D3D12_COMMAND_QUEUE_PRIORITY_HIGH){
        q.Priority=D3D12_COMMAND_QUEUE_PRIORITY_NORMAL;
        d.queue.Reset();
        hr=d.device->CreateCommandQueue(&q,IID_PPV_ARGS(&d.queue));
    }''')
# The preexisting DXGI frame-latency cap is already one on this path.
# Also forbid starting a second final GPU submission until the preceding
# one is complete. Preserve the held presentation credit and re-arbitrate
# the freshest RAW image after the fence wake. No fence wait is inserted
# into the mouse callback and no unbounded CPU spin.
main=one(main,"                // V128: final latest-frame arbitration, even if NvOFA has already started.",
    r'''                if(v130WarpEnabled_&&d.frameFence->GetCompletedValue()<lastGpuDone){
                    waitProgress(nullptr,d.frameFence.Get(),lastGpuDone,1);continue;
                }
                // V128: final latest-frame arbitration, even if NvOFA has already started.''')
main=one(main,"LONGLONG specStart=0,specLatency=freq/2000,warpBudget=0;",
    "LONGLONG specStart=0,specLatency=freq/2000,warpBudget=0,ultraCpuCost=0;")
# Use a fixed minimum guard plus measured recording/execution time. Keep
# RAW admission immediate; only prediction/reuse deadlines are phase locked.
main=one(main,"                    d.v130Warp.Submit(",
    "                    LARGE_INTEGER ultraRecordBegin{};QueryPerformanceCounter(&ultraRecordBegin);\n                    d.v130Warp.Submit(")
a=main.index("                    d.v130Warp.Submit(")
b=main.index(");",a)+2
main=main[:b]+r'''
                    LARGE_INTEGER ultraRecordEnd{};QueryPerformanceCounter(&ultraRecordEnd);
                    const auto observedCpu=std::clamp<LONGLONG>(
                        ultraRecordEnd.QuadPart-ultraRecordBegin.QuadPart,0,displayStep/2);
                    // Fast attack, gradual decay; no extra readback or wait.
                    ultraCpuCost=std::max(observedCpu,(7*ultraCpuCost+observedCpu)/8);'''+main[b:]
main=one(main,"if(v130WarpEnabled_)nextWarp=v133::NextWarp(submitTime,minStep);",
    r'''if(v130WarpEnabled_){
                    nextWarp=v133::NextWarp(submitTime,minStep);
                    // Fresh phase samples are advisory only. On VRR, tearing,
                    // mismatched targets, or unreliable statistics, keep the
                    // original QPC/credit pacing rather than guess scanout.
                    if(!d.allowTearing && d.phaseStable>=3 && d.phasePeriod>0 &&
                       d.phaseQpc>0 && now.QuadPart>=d.phaseSampleQpc &&
                       now.QuadPart-d.phaseSampleQpc<freq/2){
                        const auto margin=jf::FinalLead(displayStep,warpBudget,ultraCpuCost,freq);
                        const auto deadline=jf::PhaseDeadline(submitTime,now.QuadPart,
                            d.phaseQpc,d.phasePeriod,minStep,margin);
                        if(deadline>0){
                            nextWarp=deadline;
                            if(!reuseWarp && synthetic<generatedLimit)nextSynthetic=deadline;
                        }
                    }
                }''')
# Protect the real guard and shader cache ownership. When there is no
# current completed prediction and no in-flight speculative reader, permit
# a camera-only spare slot rather than waiting for another optical-flow
# result. Do not suppress normal speculative preparation before a slot.
main=one(main,"((!flowResolved || synthetic>=generatedLimit) && d.frameFence->GetCompletedValue()>=lastGpuDone && d.v129SpecFence->GetCompletedValue()>=specDone",
    "((!flowResolved || synthetic>=generatedLimit || !(specSequence==lastSequence && specOrdinal==synthetic && specDone)) && d.frameFence->GetCompletedValue()>=lastGpuDone && d.v129SpecFence->GetCompletedValue()>=specDone")
p.write_text(main,encoding="utf-8")
# Deterministic tests for margins, phase alignment, missed slots and
# nonmatching refresh rates, compiled by the existing Windows workflow.
rt=Path("fg/tests/jf_final_ram.cpp")
s=rt.read_text(encoding="utf-8")
s='#include "../source/jf_ultra_pacing.h"\n'+s
s=one(s,"int main(){",r'''int main(){
 {
  constexpr long long hz=3200000,period=10000;
  assert(jf::FinalLead(period,0,0,hz)==640);
  assert(jf::FinalLead(period,960,320,hz)==1600);
  assert(jf::FinalLead(period,99999,99999,hz)==5000);
  assert(jf::PhaseDeadline(198000,198100,100000,period,period,1600)==208400);
  assert(jf::PhaseDeadline(198000,220000,100000,period,period,1600)==228400);
  assert(jf::PhaseDeadline(198000,198100,100000,period,20000,1600)==0);
  assert(jf::PhaseDeadline(198000,198100,0,period,period,1600)==0);
 }
''')
rt.write_text(s,encoding="utf-8")
print("UltraLatency: one final GPU submission, supported high-priority graphics queue, measured deadline lead, stable-phase pacing and unchanged raw capture/quality guards.")


# HyperLatency: record the complete final command list before taking the
# camera sample. Bind a persistent, 256-byte-aligned per-slot CBV instead
# of inline camera constants; the existing allocator fence also protects
# the CBV. No writes after ExecuteCommandLists and no cross-thread GPU race.
cs=comp.read_text(encoding="utf-8")
cs=one(cs,"#include <array>","#include <array>\n#include <cstring>\n#include <immintrin.h>")
cs=one(cs,"    UINT64 busy_[Ring]{};",r'''    UINT64 busy_[Ring]{};
    static constexpr UINT64 PoseStride=D3D12_CONSTANT_BUFFER_DATA_PLACEMENT_ALIGNMENT;
    ComPtr<ID3D12Resource> poseBuffer_;
    BYTE* poseMapped_=nullptr;
    D3D12_GPU_VIRTUAL_ADDRESS poseAddress_=0;
    bool gpuUploadPose_=false;''')
cs=one(cs,"static_assert(sizeof(Params)==16*sizeof(float));",
    "static_assert(sizeof(Params)==16*sizeof(float));\n    static_assert(sizeof(Params)<=PoseStride && PoseStride%256==0);")
# Prefer CPU-accessible VRAM when advertised. Allocation/map failure
# falls back to standard upload memory, not an unsupported heap type.
cs=one(cs,"        D3D12_HEAP_PROPERTIES hp{};hp.Type=D3D12_HEAP_TYPE_DEFAULT;hp.CreationNodeMask=hp.VisibleNodeMask=1;",r'''        {
            D3D12_RESOURCE_DESC buf{};
            buf.Dimension=D3D12_RESOURCE_DIMENSION_BUFFER;
            buf.Width=Ring*PoseStride;buf.Height=1;
            buf.DepthOrArraySize=1;buf.MipLevels=1;buf.SampleDesc.Count=1;
            buf.Layout=D3D12_TEXTURE_LAYOUT_ROW_MAJOR;
            auto allocatePose=[&](D3D12_HEAP_TYPE type){
                D3D12_HEAP_PROPERTIES ph{};ph.Type=type;
                ph.CreationNodeMask=ph.VisibleNodeMask=1;
                poseBuffer_.Reset();poseMapped_=nullptr;
                HRESULT r=dev->CreateCommittedResource(&ph,D3D12_HEAP_FLAG_NONE,&buf,
                    D3D12_RESOURCE_STATE_GENERIC_READ,nullptr,IID_PPV_ARGS(&poseBuffer_));
                if(SUCCEEDED(r)){
                    D3D12_RANGE noRead{0,0};void* mapped=nullptr;
                    r=poseBuffer_->Map(0,&noRead,&mapped);
                    if(SUCCEEDED(r)&&mapped)poseMapped_=static_cast<BYTE*>(mapped);
                    else if(SUCCEEDED(r))r=E_FAIL;
                }
                return r;
            };
            D3D12_FEATURE_DATA_D3D12_OPTIONS16 options16{};
            if(SUCCEEDED(dev->CheckFeatureSupport(D3D12_FEATURE_D3D12_OPTIONS16,
                &options16,sizeof(options16)))&&options16.GPUUploadHeapSupported)
                gpuUploadPose_=SUCCEEDED(allocatePose(D3D12_HEAP_TYPE_GPU_UPLOAD));
            if(!gpuUploadPose_)HR(allocatePose(D3D12_HEAP_TYPE_UPLOAD),"FG pose upload allocation");
            poseAddress_=poseBuffer_->GetGPUVirtualAddress();
            if(!poseMapped_||!poseAddress_||poseAddress_%PoseStride)
                throw std::runtime_error("FG pose CBV alignment or mapping failed");
        }
        D3D12_HEAP_PROPERTIES hp{};hp.Type=D3D12_HEAP_TYPE_DEFAULT;hp.CreationNodeMask=hp.VisibleNodeMask=1;''')
cs=one(cs,"p[1].ParameterType=D3D12_ROOT_PARAMETER_TYPE_32BIT_CONSTANTS;p[1].Constants.Num32BitValues=16;",
    "p[1].ParameterType=D3D12_ROOT_PARAMETER_TYPE_CBV;p[1].Descriptor.ShaderRegister=0;p[1].Descriptor.RegisterSpace=0;")
cs=one(cs,"l->SetGraphicsRoot32BitConstants(1,16,&p,0);",
    "l->SetGraphicsRootConstantBufferView(1,poseAddress_+UINT64(slot)*PoseStride);")
# The old no-motion CPU branch could decide the wrong path if movement
# arrives after recording. Move that decision into the final pixel shader.
# Preserve the exact unwarped source on zero motion, not bilinear resampling.
cs=one(cs,"    const float4 base=picture.Load(int3(p,0));",
    "    const float4 base=picture.Load(int3(p,0));\n    [branch] if(all(delta==0.0))return base;")
cs=one(cs,"        latch(p); // latest physical input, after source preparation\n","")
a=cs.index("        if(p.dx==0.f && p.dy==0.f) {")
b=cs.index("            ID3D12Resource* mask=nullptr;",a)
# Maintain the enclosing scope used by the existing mask and rectangle
# passes. All metadata-dependent operations are still recorded as before.
cs=cs[:a]+"        { // Camera motion is selected by the GPU using the final CBV.\n"+cs[b:]
cs=one(cs,"            p.historyX=sinf(p.dx);p.historyY=cosf(p.dx);\n            p.realDx=sinf(p.dy);p.realDy=cosf(p.dy);\n","")
# The only CBV consumer is the final composite draw. No mask constants
# depend on the late sample; they were recorded from completed flow.
cs=one(cs,'        HR(l->Close(),"V130 final close");ID3D12CommandList* commands[]={l};queue->ExecuteCommandLists(1,commands);',
    r'''        HR(l->Close(),"V130 final close");
        // At this point the command list is completely recorded and closed.
        // The slot was acquired only after its previous fence completed.
        latch(p);
        p.historyX=sinf(p.dx);p.historyY=cosf(p.dx);
        p.realDx=sinf(p.dy);p.realDy=cosf(p.dy);
        std::memcpy(poseMapped_+UINT64(slot)*PoseStride,&p,sizeof(p));
        // CPU writes to write-combined upload memory finish before GPU
        // submission. Never modify this slot while its fence is outstanding.
        _mm_sfence();
        ID3D12CommandList* commands[]={l};queue->ExecuteCommandLists(1,commands);''')
# Remove stale comments about CPU-side zero-motion bypass. The equivalent
# decision is now made per pixel before mask or texture resampling.
cs=cs.replace("// JustFlow bypasses NGX until its learned model has reliable movement.",
    "// Native analytical projection: zero-motion path is an exact GPU copy.")
comp.write_text(cs,encoding="utf-8")
# Keep the prior raw ring and deadlines. The final GPU path can accept a
# new mouse report during CPU command-list recording without another pass.
# Report the exact feature mode through the existing debug channel.
cs=comp.read_text(encoding="utf-8")
cs=one(cs,"            poseAddress_=poseBuffer_->GetGPUVirtualAddress();",
    r'''            OutputDebugStringW(gpuUploadPose_?L"FG HyperLatency: GPU upload pose CBV\n":L"FG HyperLatency: system upload pose CBV\n");
            poseAddress_=poseBuffer_->GetGPUVirtualAddress();''')
comp.write_text(cs,encoding="utf-8")
# Ensure required sequencing and resource alignment assumptions remain
# auditable in CI; shader and C++ compiler also validate actual bindings.
assert cs.index("latch(p);")>cs.index('HR(l->Close(),"V130 final close");')
assert cs.index("latch(p);")<cs.index("std::memcpy(poseMapped_")
assert cs.index("std::memcpy(poseMapped_")<cs.index("queue->ExecuteCommandLists(1,commands);")
assert cs.count("SetGraphicsRootConstantBufferView(1,poseAddress_")==1
assert "if(p.dx==0.f && p.dy==0.f)" not in cs
print("HyperLatency: persistent fence-owned CBV, optional GPU upload heap, post-Close pre-submit input latch, exact zero-motion pixel path. No in-flight writes.")


# DirectLatency: two native-size prediction render targets. Retain the
# last accepted one directly and render the next prediction into the other.
# All producer and consumer fences are preserved. The retained image is
# never the next speculative destination, even across real-frame arrivals.
(root/"jf_direct_surfaces.h").write_text(r'''#pragma once
namespace jf {
inline constexpr unsigned NoPrediction=2;
inline constexpr unsigned NextPrediction(unsigned retained) noexcept {
    return retained==0?1u:0u;
}
inline constexpr unsigned PredictionTable(unsigned surface,unsigned realIndex) noexcept {
    return 6u+2u*surface+realIndex;
}
}
''',encoding="utf-8")
main=p.read_text(encoding="utf-8")
main='#include "jf_direct_surfaces.h"\n'+main
main=one(main,"    ComPtr<ID3D12Resource> v129Surface;",
    "    ComPtr<ID3D12Resource> v129Surface,v129SurfaceAlternate;")
main=one(main,'            D3D12_DESCRIPTOR_HEAP_DESC sr{};sr.Type=D3D12_DESCRIPTOR_HEAP_TYPE_RTV;sr.NumDescriptors=1;',
    r'''            if(v130WarpEnabled_){
                HR(d.device->CreateCommittedResource(&sh,D3D12_HEAP_FLAG_NONE,&sd,
                    D3D12_RESOURCE_STATE_COMMON,nullptr,IID_PPV_ARGS(&d.v129SurfaceAlternate)),
                    "DirectLatency alternate prediction surface");
                d.v130Warp.BindDirectPredictions(d.device.Get(),d.v129Surface.Get(),d.v129SurfaceAlternate.Get());
            }
            D3D12_DESCRIPTOR_HEAP_DESC sr{};sr.Type=D3D12_DESCRIPTOR_HEAP_TYPE_RTV;sr.NumDescriptors=v130WarpEnabled_?2u:1u;''')
main=one(main,"            const auto specRtv=d.v129RtvHeap->GetCPUDescriptorHandleForHeapStart();\n            d.device->CreateRenderTargetView(d.v129Surface.Get(),nullptr,specRtv);",
    r'''            const auto specRtv0=d.v129RtvHeap->GetCPUDescriptorHandleForHeapStart();
            auto specRtv1=specRtv0;
            specRtv1.ptr+=d.device->GetDescriptorHandleIncrementSize(D3D12_DESCRIPTOR_HEAP_TYPE_RTV);
            d.device->CreateRenderTargetView(d.v129Surface.Get(),nullptr,specRtv0);
            if(v130WarpEnabled_)d.device->CreateRenderTargetView(d.v129SurfaceAlternate.Get(),nullptr,specRtv1);
            auto specRtv=specRtv0;
            ID3D12Resource* specTarget=d.v129Surface.Get();''')
main=one(main,'                    HR(d.v129SpecAllocator->Reset(),"V129 speculative allocator reset");',
    r'''                    if(v130WarpEnabled_){
                        // A completed final graphics fence is already required
                        // by this launch condition, as is the previous spec fence.
                        const unsigned writeSlot=jf::NextPrediction(d.v130Warp.RetainedPrediction());
                        specTarget=writeSlot?d.v129SurfaceAlternate.Get():d.v129Surface.Get();
                        specRtv=writeSlot?specRtv1:specRtv0;
                    }
                    HR(d.v129SpecAllocator->Reset(),"V129 speculative allocator reset");''')
main=one(main,"d.extrapolator.Draw(d.v129SpecList.Get(),d.rootSignature.Get(),d.v129Surface.Get(),specRtv,",
    "d.extrapolator.Draw(d.v129SpecList.Get(),d.rootSignature.Get(),specTarget,specRtv,")
main=one(main,"(!real&&!reuseWarp)?d.v129Surface.Get():nullptr,",
    "(!real&&!reuseWarp)?specTarget:nullptr,")
main=one(main,"if(!real&&!reuseWarp)specCopyDone=warpDone; // protect FG source until cache copy completes",
    "if(!real&&!reuseWarp)specCopyDone=warpDone; // protect directly sampled prediction until final fence")
p.write_text(main,encoding="utf-8")

cs=comp.read_text(encoding="utf-8")
cs=one(cs,'#include "dlss_bridge.h"','#include "dlss_bridge.h"\n#include "jf_direct_surfaces.h"')
cs=one(cs,"    UINT64 busy_[Ring]{};",
    r'''    UINT64 busy_[Ring]{};
    ComPtr<ID3D12Resource> directPrediction_[2];
    unsigned retainedPrediction_=jf::NoPrediction;
    ComPtr<ID3D12CommandAllocator> directBundleAllocator_;
    ComPtr<ID3D12GraphicsCommandList> directBundles_[Ring][6];
    bool directBundlesReady_=false;''')
cs=one(cs,"sh.NumDescriptors=6*TexCount;","sh.NumDescriptors=10*TexCount;")
# All descriptors are immutable once initialized. The two generated
# texture variants each have both current-real/mask index combinations.
# Use device-created SRVs, not CopyDescriptors from a shader-visible heap.
cs=one(cs,"    bool HasCache() const {return haveCache_;}",
    r'''    unsigned RetainedPrediction()const noexcept {
        return haveCache_&&!cacheIsReal_?retainedPrediction_:jf::NoPrediction;
    }
    void BindDirectPredictions(ID3D12Device* dev,ID3D12Resource* a,ID3D12Resource* b){
        if(!a||!b||a==b)throw std::runtime_error("DirectLatency needs two different prediction textures");
        directPrediction_[0]=a;directPrediction_[1]=b;
        for(UINT j=0;j<2;++j)for(UINT i=0;i<2;++i){
            auto cpu=srv_->GetCPUDescriptorHandleForHeapStart();
            cpu.ptr+=SIZE_T(jf::PredictionTable(j,i))*TexCount*stride_;
            ID3D12Resource* rs[]={directPrediction_[j].Get(),real_[i].Get(),real_[1-i].Get(),
                mask_[i].Get(),mask_[1-i].Get(),cache_.Get()};
            static_assert(sizeof(rs)/sizeof(rs[0])==TexCount);
            for(auto* r:rs){
                D3D12_SHADER_RESOURCE_VIEW_DESC desc{};
                desc.Format=r->GetDesc().Format;desc.ViewDimension=D3D12_SRV_DIMENSION_TEXTURE2D;
                desc.Shader4ComponentMapping=D3D12_DEFAULT_SHADER_4_COMPONENT_MAPPING;
                desc.Texture2D.MipLevels=1;
                dev->CreateShaderResourceView(r,&desc,cpu);cpu.ptr+=stride_;
            }
        }
        // One immutable bundle for each combination of fence-owned pose
        // slot and immutable SRV table. The parent sets its own backbuffer
        // RTV, viewport, scissors and resource barriers.
        HRESULT hr=dev->CreateCommandAllocator(D3D12_COMMAND_LIST_TYPE_BUNDLE,
            IID_PPV_ARGS(&directBundleAllocator_));
        if(SUCCEEDED(hr)){
            bool ok=true;
            for(UINT slot=0;slot<Ring&&ok;++slot)for(UINT t=0;t<6&&ok;++t){
                auto& bundle=directBundles_[slot][t];
                hr=dev->CreateCommandList(0,D3D12_COMMAND_LIST_TYPE_BUNDLE,
                    directBundleAllocator_.Get(),nativeComposite_.Get(),IID_PPV_ARGS(&bundle));
                if(FAILED(hr)){ok=false;break;}
                bundle->SetGraphicsRootSignature(root_.Get());
                ID3D12DescriptorHeap* heaps[]={srv_.Get()};
                bundle->SetDescriptorHeaps(1,heaps);
                auto gpu=srv_->GetGPUDescriptorHandleForHeapStart();
                gpu.ptr+=SIZE_T(t+4)*TexCount*stride_;
                bundle->SetGraphicsRootDescriptorTable(0,gpu);
                bundle->SetGraphicsRootConstantBufferView(1,poseAddress_+UINT64(slot)*PoseStride);
                bundle->IASetPrimitiveTopology(D3D_PRIMITIVE_TOPOLOGY_TRIANGLELIST);
                bundle->DrawInstanced(3,1,0,0);
                ok=SUCCEEDED(bundle->Close());
            }
            directBundlesReady_=ok;
        }
        // Bundle creation is optional: the ordinary direct-list draw
        // remains available and uses the same shader and source textures.
        OutputDebugStringW(directBundlesReady_?L"FG DirectLatency: reusable draw bundles ready\n":
            L"FG DirectLatency: standard direct-list draw\n");
    }
    bool HasCache() const {return haveCache_;}''')
cs=one(cs,"                if(!generatedSource)throw std::runtime_error(\"V131 completed FG source missing\");\n                Barrier(l,generatedSource,D3D12_RESOURCE_STATE_COMMON,D3D12_RESOURCE_STATE_COPY_SOURCE);\n                Copy(l,cache_.Get(),generatedSource);\n                Barrier(l,generatedSource,D3D12_RESOURCE_STATE_COPY_SOURCE,D3D12_RESOURCE_STATE_COMMON);",
    r'''                if(generatedSource==directPrediction_[0].Get()&&generatedSource)retainedPrediction_=0;
                else if(generatedSource==directPrediction_[1].Get()&&generatedSource)retainedPrediction_=1;
                else throw std::runtime_error("DirectLatency completed prediction texture not registered");
                // No CopyResource here: the texture remains owned by the
                // cache until another image replaces it.''')
cs=one(cs,"            cacheIsReal_=real;haveCache_=true;",
    "            cacheIsReal_=real;haveCache_=true;\n            if(real)retainedPrediction_=jf::NoPrediction;")
cs=one(cs,"        auto* input=cacheIsReal_?real_[index_].Get():cache_.Get();",
    r'''        if(!cacheIsReal_&&retainedPrediction_>1)throw std::runtime_error("DirectLatency no retained prediction");
        auto* input=cacheIsReal_?real_[index_].Get():directPrediction_[retainedPrediction_].Get();
        if(!cacheIsReal_)Barrier(l,input,D3D12_RESOURCE_STATE_COMMON,Read);''')
cs=one(cs,"draw(nativeComposite_.Get(),(cacheIsReal_?4:0)+index_,target);",
    "draw(nativeComposite_.Get(),cacheIsReal_?4+index_:jf::PredictionTable(retainedPrediction_,index_),target);")
# Only the final draw uses this lambda now. Keep all CPU mask recording,
# resource ownership and rectangle restoration unchanged. Reuse bundles
# only when successfully created; otherwise record the same draw inline.
a=cs.index("        auto draw=[&](ID3D12PipelineState* ps,UINT table,D3D12_CPU_DESCRIPTOR_HANDLE dst)")
b=cs.index("\n",cs.index("l->DrawInstanced(3,1,0,0);};",a))
cs=cs[:a]+r'''        auto draw=[&](ID3D12PipelineState* ps,UINT table,D3D12_CPU_DESCRIPTOR_HANDLE dst){
            ID3D12DescriptorHeap* heaps[]={srv_.Get()};l->SetDescriptorHeaps(1,heaps);
            D3D12_VIEWPORT vp{0,0,float(w_),float(h_),0,1};
            D3D12_RECT sc{0,0,LONG(w_),LONG(h_)};
            l->RSSetViewports(1,&vp);l->RSSetScissorRects(1,&sc);
            l->OMSetRenderTargets(1,&dst,FALSE,nullptr);
            if(directBundlesReady_&&ps==nativeComposite_.Get()&&table>=4&&table<10){
                l->ExecuteBundle(directBundles_[slot][table-4].Get());
            }else{
                l->SetPipelineState(ps);l->SetGraphicsRootSignature(root_.Get());
                auto gpu=srv_->GetGPUDescriptorHandleForHeapStart();
                gpu.ptr+=SIZE_T(table)*TexCount*stride_;
                l->SetGraphicsRootDescriptorTable(0,gpu);
                l->SetGraphicsRootConstantBufferView(1,poseAddress_+UINT64(slot)*PoseStride);
                l->IASetPrimitiveTopology(D3D_PRIMITIVE_TOPOLOGY_TRIANGLELIST);
                l->DrawInstanced(3,1,0,0);
            }
        };'''+cs[b:]
cs=one(cs,"        if(measure){\n            l->EndQuery(costQueries_.Get(),D3D12_QUERY_TYPE_TIMESTAMP,slot*2+1);",
    "        if(!cacheIsReal_)Barrier(l,input,Read,D3D12_RESOURCE_STATE_COMMON);\n        if(measure){\n            l->EndQuery(costQueries_.Get(),D3D12_QUERY_TYPE_TIMESTAMP,slot*2+1);")
# Cached source identity is invalidated on discontinuity. Outstanding work
# still follows the existing fence checks before any resource is reused.
cs=one(cs,"void ResetHistory(){haveCache_=haveReal_=cacheIsReal_=false;",
    "void ResetHistory(){retainedPrediction_=jf::NoPrediction;haveCache_=haveReal_=cacheIsReal_=false;")
comp.write_text(cs,encoding="utf-8")
assert "Copy(l,cache_.Get(),generatedSource)" not in cs
assert "l->ExecuteBundle(directBundles_[slot][table-4].Get())" in cs
assert "if(!cacheIsReal_)Barrier(l,input,Read,D3D12_RESOURCE_STATE_COMMON);" in cs
# Verify texture selection and descriptor mapping across consecutive
# predictions and real-frame resets without requiring a GPU.
rt=Path("fg/tests/jf_final_ram.cpp")
s=rt.read_text(encoding="utf-8")
s='#include "../source/jf_direct_surfaces.h"\n'+s
s=one(s,"int main(){",r'''int main(){
 {
  unsigned retained=jf::NoPrediction;
  for(unsigned n=0;n<1000;++n){
    const unsigned next=jf::NextPrediction(retained);
    assert(next<2&&next!=retained);
    assert(jf::PredictionTable(next,0)==6+2*next);
    assert(jf::PredictionTable(next,1)==7+2*next);
    retained=next;
    if(n%17==0)retained=jf::NoPrediction;
  }
  assert(jf::NextPrediction(0)==1&&jf::NextPrediction(1)==0);
  assert(jf::NextPrediction(jf::NoPrediction)==0);
 }
''')
rt.write_text(s,encoding="utf-8")
print("DirectLatency: two immutable prediction SRV/RTV sets, no generated-frame cache copy, optional recorded draw bundles, post-recording pose latch and original protection/fences.")


# Native Layer Isolation: conservative automatic screen-space priors,
# temporal RGB evidence and the existing motion/HUD confidence. This is
# heuristic segmentation of RGB, not access to the game's object layers.
# The current real-image mask is independent of OFA readiness.
native_core=r'''
bool NativeCore(float2 uv,float2 extent)
{
    // Resolution-aware crosshair envelope (includes a small amount of world).
    const float2 d=abs((uv-.5)*extent);
    const float scale=max(.5,extent.y/1080.0);
    if(max(d.x,d.y)<=25.0*scale)return true;
    // Conservative first-person weapon/hand envelope, symmetric for left-
    // and right-handed viewmodels. The outer world can remain frozen here.
    const float y=uv.y;
    const float halfWidth=min(.49,.105+1.12*(y-.50));
    return y>.50 && abs(uv.x-.5)<halfWidth;
}
'''
# Add hard native protection to BOTH extrapolation routes. Keep weight
# generation intact and forbid core/known-static source samples when the
# cached weight texture is valid. No new readback, queue wait or model.
def isolate_extrap(shader):
    a=shader.index("float StaticWeight(")
    shader=shader[:a]+native_core+"\n"+shader[a:]
    shader=one(shader,"    float4 c = src.SampleLevel(samp, saturate(suv), 0);",r'''    const float2 extent=float2(w,h);
    bool protectedSample=NativeCore(uv,extent)||NativeCore(saturate(suv),extent);
    [branch] if(reuseWeights!=0&&!protectedSample){
        const int2 last=int2(w-1,h-1);
        const int2 p=int2(floor(saturate(suv)*extent-.5));
        const int2 p0=clamp(p,int2(0,0),last),p1=clamp(p+int2(1,0),int2(0,0),last);
        const int2 p2=clamp(p+int2(0,1),int2(0,0),last),p3=clamp(p+1,int2(0,0),last);
        protectedSample=max(max(cachedWeight.Load(int3(p0,0)),cachedWeight.Load(int3(p1,0))),
            max(cachedWeight.Load(int3(p2,0)),cachedWeight.Load(int3(p3,0))))>=.65;
    }
    float4 c=protectedSample?src[id.xy]:src.SampleLevel(samp,saturate(suv),0);''')
    shader=one(shader,"    [branch] if (ws > 0.001)",
        "    [branch] if(protectedSample||ws>=.65)c=src[id.xy];\n    else if (ws > 0.001)")
    return shader
assets=Path("fg/justflow-original")
for n in ["warp-native-center.hlsl","warp-direct-cached.hlsl"]:
    asset=assets/n
    asset.write_text(isolate_extrap(asset.read_text(encoding="utf-8")),encoding="utf-8")
ex=root/"v117_extrapolation.h"
s=ex.read_text(encoding="utf-8")
for delim in ["JFCOMPUTE","JFDIRECT"]:
    a=s.index('R"'+delim+'(')+len('R"'+delim+'(')
    b=s.index(')'+delim+'";',a)
    s=s[:a]+isolate_extrap(s[a:b])+s[b:]
ex.write_text(s,encoding="utf-8")

# Hard weights for native foreground in the existing per-real-pair
# fused motion/history dispatch, matching both extrapolation routes.
def isolate_weights(shader):
    a=shader.index("float StaticWeight(")
    shader=shader[:a]+native_core+"\n"+shader[a:]
    return one(shader," weightOut[id.xy]=max(StaticWeight(uv,v/float2(w,h)),smoothstep(.65,.95,confidence));",
        " weightOut[id.xy]=(NativeCore(uv,float2(w,h))||confidence>=.65)?1.0:StaticWeight(uv,v/float2(w,h));")
asset=assets/"expand-protect-fused.hlsl"
asset.write_text(isolate_weights(asset.read_text(encoding="utf-8")),encoding="utf-8")
s=ex.read_text(encoding="utf-8")
a=s.index('R"CONVERT(')+len('R"CONVERT(');b=s.index(')CONVERT";',a)
s=s[:a]+isolate_weights(s[a:b])+s[b:]
ex.write_text(s,encoding="utf-8")

# One independent R8 layer mask per real captured frame. It is rendered
# after the real-image copy and before the final draw on the same queue.
# Camera-only and generated presentations reuse it without another mask
# pass. The existing optical-flow mask remains additional evidence.
cs=comp.read_text(encoding="utf-8")
cs=one(cs,"    UINT64 busy_[Ring]{};",
    "    UINT64 busy_[Ring]{};\n    ComPtr<ID3D12Resource> nativeLayer_;\n    ComPtr<ID3D12PipelineState> nativeLayerPso_;")
cs=one(cs,"Texture2D<float4> nativeWarp:register(t5);",
    "Texture2D<float> nativeLayer:register(t5);\nTexture2D<float4> realOld:register(t2);")
layer_shader=native_core+r'''
float RGBDiff(float3 a,float3 b)
{
    const float3 d=abs(a-b);
    return max(d.x,max(d.y,d.z));
}
float PSLayerMask(V i):SV_Target
{
    uint w,h;
    realNow.GetDimensions(w,h);
    const float2 extent=float2(w,h);
    const float2 uv=i.p.xy/extent;
    [branch] if(NativeCore(uv,extent))return 1;
    // Only search likely HUD regions. Spatial and temporal edge evidence
    // protects text, icons, radar and ammo without freezing the whole screen.
    const bool hudZone=(uv.y<.23)||(uv.y>.78)||
        ((uv.x<.17||uv.x>.83)&&uv.y<.43);
    [branch] if(!hudZone)return 0;
    const int2 p=int2(i.p.xy),last=int2(w-1,h-1);
    const float3 c=realNow.Load(int3(p,0)).rgb;
    const float3 o=realOld.Load(int3(p,0)).rgb;
    float edge=0,change=0;
    const int2 taps[4]={int2(-2,0),int2(2,0),int2(0,-2),int2(0,2)};
    [unroll] for(uint k=0;k<4;++k){
        const int2 q=clamp(p+taps[k],int2(0,0),last);
        const float3 n=realNow.Load(int3(q,0)).rgb;
        edge=max(edge,RGBDiff(n,c));
        change=max(change,RGBDiff(n,realOld.Load(int3(q,0)).rgb));
    }
    const float bright=max(c.x,max(c.y,c.z));
    const float sat=bright-min(c.x,min(c.y,c.z));
    const bool stable=RGBDiff(c,o)<.055;
    const bool ink=(bright>.64||sat>.43)&&edge>.095;
    return (ink||(stable&&edge>.085&&change>.035))?1.0:0.0;
}
'''
cs=one(cs,"float MaskAt(int2 p)",layer_shader+"\nfloat MaskAt(int2 p)")
cs=one(cs,"    [branch] if(flowIndex<.5)return 0;",
    "    [branch] if(nativeLayer.Load(int3(p,0))>.5)return 1;\n    [branch] if(flowIndex<.5)return 0;")
# All detected foreground comes from the exact same native real-image
# coordinate, even for generated presentations and zero mouse motion.
cs=one(cs,"    [branch] if(all(delta==0.0))return base;","")
cs=one(cs,"    [branch] if(MaskAt(p)>.5)return base;",
    "    [branch] if(MaskAt(p)>.5)return realNow.Load(int3(p,0));\n    [branch] if(all(delta==0.0))return base;")
cs=one(cs,"    [branch] if(MaskAt(srcP)>.5)return base;",
    "    [branch] if(MaskAt(srcP)>.5)return realNow.Load(int3(p,0));")
cs=one(cs,"    [branch] if(flowIndex>.5){\n        const int2 a=int2(floor(suv/pixel-.5));",
    "    {\n        const int2 a=int2(floor(suv/pixel-.5));")
cs=one(cs,"MaskAt(clamp(a+int2(1,1),int2(0,0),last))))>.5)return base;",
    "MaskAt(clamp(a+int2(1,1),int2(0,0),last))))>.5)return realNow.Load(int3(p,0));")
# Keep immutable descriptor tables. Mask-rendering tables 2/3 bind the
# old dummy t5 resource instead of the R8 texture being rendered to.
cs=one(cs,"        D3D12_DESCRIPTOR_HEAP_DESC sh{};",
    r'''        auto nativeLayerDesc=colorDesc;
        nativeLayerDesc.Format=DXGI_FORMAT_R8_UNORM;
        nativeLayerDesc.Flags=D3D12_RESOURCE_FLAG_ALLOW_RENDER_TARGET;
        HR(dev->CreateCommittedResource(&hp,D3D12_HEAP_FLAG_NONE,&nativeLayerDesc,Read,
            nullptr,IID_PPV_ARGS(&nativeLayer_)),"NativeLayer R8 protection texture");
        D3D12_DESCRIPTOR_HEAP_DESC sh{};''')
cs=one(cs,"rh.NumDescriptors=jf::centerRadius?3:2;","rh.NumDescriptors=4;")
cs=one(cs,"rstride_=dev->GetDescriptorHandleIncrementSize(rh.Type);",
    "rstride_=dev->GetDescriptorHandleIncrementSize(rh.Type);\n        dev->CreateRenderTargetView(nativeLayer_.Get(),nullptr,MaskRtv(3));")
cs=one(cs,"mask_[(table<2||table>=4)?i:1-i].Get(),mask_[1-i].Get(),cache_.Get()};",
    "mask_[(table<2||table>=4)?i:1-i].Get(),mask_[1-i].Get(),table>=4?nativeLayer_.Get():cache_.Get()};")
cs=one(cs,"mask_[i].Get(),mask_[1-i].Get(),cache_.Get()};",
    "mask_[i].Get(),mask_[1-i].Get(),nativeLayer_.Get()};")
cs=one(cs,'pso("PSNative",desc.Format,nativeComposite_);',
    'pso("PSNative",desc.Format,nativeComposite_);pso("PSLayerMask",DXGI_FORMAT_R8_UNORM,nativeLayerPso_);')
cs=one(cs,"        if(real)haveReal_=true;",
    r'''        if(real){
            // This shader reads only the two native RGB history textures.
            // No late pose constants, no OFA dependency, no extra CPU wait.
            Barrier(l,nativeLayer_.Get(),Read,D3D12_RESOURCE_STATE_RENDER_TARGET);
            draw(nativeLayerPso_.Get(),2+index_,MaskRtv(3));
            Barrier(l,nativeLayer_.Get(),D3D12_RESOURCE_STATE_RENDER_TARGET,Read);
            haveReal_=true;
        }''')
# Explicit user rectangles, if configured, also use native real pixels.
# They are never restored from the extrapolated prediction texture.
cs=one(cs,"                Barrier(l,input,Read,D3D12_RESOURCE_STATE_COPY_SOURCE);",
    "                auto* nativeRectSource=real_[index_].Get();\n                Barrier(l,nativeRectSource,Read,D3D12_RESOURCE_STATE_COPY_SOURCE);")
cs=one(cs,"src.pResource=input;dst.pResource=back;",
    "src.pResource=nativeRectSource;dst.pResource=back;")
cs=one(cs,"                Barrier(l,input,D3D12_RESOURCE_STATE_COPY_SOURCE,Read);",
    "                Barrier(l,nativeRectSource,D3D12_RESOURCE_STATE_COPY_SOURCE,Read);")
comp.write_text(cs,encoding="utf-8")
assert "if(MaskAt(p)>.5)return realNow.Load" in cs
assert cs.index("if(MaskAt(p)>.5)")<cs.index("if(all(delta==0.0))")
assert "draw(nativeLayerPso_.Get(),2+index_,MaskRtv(3));" in cs
assert "src.pResource=nativeRectSource" in cs
print("Native Layer Isolation: automatic conservative weapon/crosshair core, real-frame R8 temporal HUD mask, hard native foreground restore and source rejection, existing motion evidence. RGB heuristics, not semantic game layers.")
