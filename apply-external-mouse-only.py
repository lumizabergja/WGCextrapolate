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
