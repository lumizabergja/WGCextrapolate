from pathlib import Path
root=Path("fg")
def once(s,a,b):
    if s.count(a)!=1: raise RuntimeError("AI depth anchor mismatch: "+a[:100])
    return s.replace(a,b)
p=root/"source/ultra_native_framewarp.h"
s=p.read_text()
s=once(s,'#include "pre_fg_warp.h"','#include "pre_fg_warp.h"\n#include "ultra_metric_depth.h"')
s=once(s,'    PreFgWarp native_;','    PreFgWarp native_;\n    UltraMetricDepth ai_;')
s=once(s,'        dh.Type=D3D12_DESCRIPTOR_HEAP_TYPE_CBV_SRV_UAV;', '        ai_.Init(dev,w,h,depth_.Get(),directory);\n        dh.Type=D3D12_DESCRIPTOR_HEAP_TYPE_CBV_SRV_UAV;')
s=once(s,'        Barrier(list,back,D3D12_RESOURCE_STATE_PRESENT,D3D12_RESOURCE_STATE_NON_PIXEL_SHADER_RESOURCE);','''        ai_.Capture(list,back,fence,done,timestamp);
        if(!ai_.Apply(list,index,depth_.Get(),timestamp,sample)){
            // No valid AI result: show the untouched real frame, do not register fake flat geometry.
            Check(list->Close(),"AI depth capture close");
            ID3D12CommandList* submitted[]={list};queue->ExecuteCommandLists(1,submitted);
            Check(queue->Signal(fence,done),"AI depth capture fence");slot.busy=done;return;
        }
        Barrier(list,back,D3D12_RESOURCE_STATE_PRESENT,D3D12_RESOURCE_STATE_NON_PIXEL_SHADER_RESOURCE);''')
s=once(s,'void Shutdown() {native_.Shutdown();}','void Shutdown() {ai_.Shutdown();native_.Shutdown();}')
p.write_text(s)
(root/"source/ultra_metric_depth.h").write_text(Path("ultra_metric_depth.h").read_text())
p=root/"source/main.cpp"
s=p.read_text()
s=once(s,'Reflex 2 / Native Frame Warp (experimental)','Reflex 2 / Native Frame Warp + AI Depth (experimental)')
p.write_text(s)
# Retain the prior Anti-Ghosting shader changes, with strict anchor checks.
patches={
"v117_extrapolation.h":[
("float confidence=(1-smoothstep(.045,.20,residual))*(1-smoothstep(.003,.025,sqrt(dot(diff,diff))));","float confidence=(residual<.075 && length(diff/motionInv)*max(horizon,.25)<2.5)?1:0;"),
("return lerp(base,next,saturate(confidence));","return confidence>.5?next:base;")],
"ultra_native_framewarp.h":[
("return lerp(world,Original.Load(int3(p,0)),smoothstep(.11,.72,Mask.Load(int3(p,0))));","return Mask.Load(int3(p,0))>.48?Original.Load(int3(p,0)):world;"),
("float2 mapped=lerp(q,uv,smoothstep(.10,.76,weight));","float2 mapped=weight>.48?uv:q;"),
("scene=lerp(lerp(scene,base,.65*edge),recovered,agree*clean*edge);","if(agree*clean>.75 && edge>.25)scene=recovered;")],
"v130_protected_warp.h":[
("float weight=lerp(observed,prev,.38*evidence*(1-smoothstep(.02,.09,best)));","float weight=lerp(observed,prev,.12*evidence*(1-smoothstep(.02,.09,best)));"),
("float4 recovered=lerp(base,cb,oldWeight);recovered=lerp(recovered,ca,va);","float4 recovered=va>.65?ca:(oldWeight>.75?cb:base);"),
("scene=lerp(recovered,scene,valid);","scene=valid>.65?scene:recovered;"),
("return lerp(world,layer,protect);","return protect>.5?layer:world;")]}
for name,edits in patches.items():
    p=root/"source"/name
    s=p.read_text()
    for a,b in edits:s=once(s,a,b)
    p.write_text(s)
p=root/"build-v64.cmd"
s=p.read_text()
s=once(s,' /I "."',' /I "." /I "..\\ai-runtime\\include"')
s=once(s,' /link /LTCG',' /link "..\\ai-runtime\\onnxruntime.lib" /LTCG')
p.write_text(s)
print("Native AI depth and Anti-Ghosting patches applied")
