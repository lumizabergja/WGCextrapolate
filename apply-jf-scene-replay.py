from pathlib import Path
import re
root=Path("fg/source")
def sub(s,a,b):
    assert s.count(a)==1,"scene replay anchor mismatch: "+a[:150]
    return s.replace(a,b,1)
p=root/"justflow-native-latewarp.h"
s=p.read_text(encoding="utf-8")
# Actual native registration API accepts externally prepared, same-device,
# same-anchor projected depth/motion and camera resources. The legacy live
# FG call remains unchanged. Never silently use flat depth in scene replay.
s=sub(s,"    // Each new image, real or synthetic, is a new anchor for NGX.",
"""    struct SceneInput {
        ID3D12Resource* depth;
        ID3D12Resource* motion;
        const float* projection;
        const float* sourceView;
        const float* targetView;
    };
    // Each new image, real or synthetic, is a new anchor for NGX.""")
s=sub(s,"float yaw,float pitch,float tx,float ty){",
"""float yaw,float pitch,float tx,float ty,const SceneInput* scene=nullptr){
        if(scene){
            if(!scene->depth||!scene->motion||!scene->projection||!scene->sourceView||!scene->targetView)
                throw std::runtime_error("Incomplete Scene3D NGX input");
            const auto d=scene->depth->GetDesc(),m=scene->motion->GetDesc();
            if(d.Width!=dw_||d.Height!=dh_||d.Format!=DXGI_FORMAT_R32_FLOAT||
               m.Width!=dw_||m.Height!=dh_||m.Format!=DXGI_FORMAT_R16G16_FLOAT)
                throw std::runtime_error("Scene3D resource dimensions or format mismatch");
        }""")
s=sub(s,"memcpy(proj_,projection,sizeof(projection));View(source_,0,0);View(target_,yaw,pitch);",
"""if(scene){
            memcpy(proj_,scene->projection,sizeof(proj_));
            memcpy(source_,scene->sourceView,sizeof(source_));
            memcpy(target_,scene->targetView,sizeof(target_));
            for(unsigned i=0;i<16;++i)if(!std::isfinite(proj_[i])||!std::isfinite(source_[i])||!std::isfinite(target_[i]))
                throw std::runtime_error("Nonfinite Scene3D camera matrices");
        }else{
            memcpy(proj_,projection,sizeof(projection));View(source_,0,0);View(target_,yaw,pitch);
        }""")
s=sub(s,'p->Set("Depth",depth_.Get());p->Set("MotionVectors",motion_.Get());',
'p->Set("Depth",scene?scene->depth:depth_.Get());p->Set("MotionVectors",scene?scene->motion:motion_.Get());')
s=sub(s,'if(!registered_||registeredColor_!=color||registeredMask_!=mask){eval(1);Uav(l,output_.Get());registered_=true;registeredColor_=color;registeredMask_=mask;}',
'''if(scene||!registered_||registeredColor_!=color||registeredMask_!=mask){
            if(scene)p->Set("Latewarp.WorldToViewMatrix",static_cast<void*>(source_));
            eval(1);Uav(l,output_.Get());registered_=true;registeredColor_=color;registeredMask_=mask;
            if(scene)p->Set("Latewarp.WorldToViewMatrix",static_cast<void*>(target_));
        }''')
# Do not allow replay registration state to be reused by a later legacy call.
s=sub(s,"eval(0);Uav(l,output_.Get());","eval(0);Uav(l,output_.Get());if(scene)Invalidate();")
p.write_text(s,encoding="utf-8")
# Use the same native class and linked NGX SDK as FG, but exercise the new
# input path explicitly from a separate offline mode rather than claiming
# a nonexistent live DA3 producer.
(root/"jf_scene_replay.h").write_text(Path("scene3d/jf_scene_replay.h").read_text(encoding="utf-8"),encoding="utf-8")
p=root/"main.cpp"
s=p.read_text(encoding="utf-8")
s=sub(s,'#include "v130_protected_warp.h"','#include "v130_protected_warp.h"\n#include "jf_scene_replay.h"')
# Match actual Windows entry point, not call sites.
m=re.search(r'\b(?:wWinMain|WinMain)\s*\([^{};]*\)\s*\{',s)
assert m,"Windows entry point missing"
s=s[:m.end()]+"\n    if(const int sceneReplay=jf_scene::TryReplay();sceneReplay>=0)return sceneReplay;\n"+s[m.end():]
p.write_text(s,encoding="utf-8")
print("Native LateWarp external geometry inputs and offline Scene3D replay connected; live capture/DA3 path untouched.")
