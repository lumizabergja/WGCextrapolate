from pathlib import Path
import re
root=Path("fg/source")
def one(s,a,b):
    if s.count(a)!=1: raise RuntimeError("V7 event geometry anchor: "+a[:140]+" count="+str(s.count(a)))
    return s.replace(a,b,1)
# Replace V6 GPU inference implementation without touching its compositor
# integration, extrapolator or native protection.
h=Path("jf_gpu_depth_v7.h").read_text(encoding="utf-8")
(root/"jf_ai_depth.h").write_text(h,encoding="utf-8")
for name,body in re.findall(r'char (prepShader|postShader)\[\]=R"HLSL\((.*?)\)HLSL";',h,re.S):
    Path("fg/justflow-original/v6-"+name+".hlsl").write_text(body,encoding="utf-8")
# Fix the V2 capture pose update if an atomic raw-ring sample is overwritten
# while being read. Do not integrate partial counts or advance the cursor.
p=root/"jf_mouse.cpp"
s=p.read_text(encoding="utf-8")
s=one(s,"double c[2][2];Sum(consumed,delayed,c);",
      "double c[2][2];if(!Sum(consumed,delayed,c)){yaw=float(pose.yaw);pitch=float(pose.pitch);return false;}")
p.write_text(s,encoding="utf-8")
print("V7 event-driven capture/inference worker, adaptive inference duty, descriptor lifetime gate, checked camera history; existing V6 GPU depth and FG retained.")
