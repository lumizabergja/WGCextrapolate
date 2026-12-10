from pathlib import Path
p=Path("fg/source/justflow-native-latewarp.h")
s=p.read_text(encoding="utf-8")
def one(a,b):
    global s
    if s.count(a)!=1: raise RuntimeError("Official NGX adapter anchor: "+a[:100])
    s=s.replace(a,b,1)
# SDK contract copied from NVIDIA's public sample, NGXWrapper.cpp,
# commit 94da85b6594e6c5109e84f995f5969811014c71f.
# No hand-declared ABI or private-string fallback.
one('#include "nvsdk_ngx.h"', '''#include "nvsdk_ngx.h"
#if !__has_include("nvsdk_ngx_helpers_latewarp.h")
#error FG official Frame Warp requires the authorized NVIDIA NGX Frame Warp SDK headers and matching libraries.
#endif
#include "nvsdk_ngx_helpers_latewarp.h"''')
one('        params_->Set("Latewarp.Output.Width",w);params_->Set("Latewarp.Output.Height",h);\n        const auto result=NVSDK_NGX_D3D12_CreateFeature(l.Get(),NVSDK_NGX_Feature_Reserved15,params_,&feature_);','''        NVSDK_NGX_Latewarp_Create_Params create{};
        create.InOutputWidth=w;create.InOutputHeight=h;
        const auto result=NGX_D3D12_CREATE_LATEWARP_EXT(l.Get(),&feature_,params_,&create);''')
a=s.index("        auto* p=params_;",s.index("    void Evaluate("))
b=s.index("\n    }\n    void Shutdown",a)
s=s[:a]+r'''        NVSDK_NGX_D3D12_Latewarp_Eval_Params eval{};
        eval.InBackbuffer=color;
        eval.InHudlessColor=color;
        eval.InUIColorAlpha=ui_.Get();
        eval.InDepth=depth_.Get();
        eval.InMotionVectors=motion_.Get();
        eval.OutColor=output_.Get();
        // Our only protection is motion magnitude; no semantic HUD mask.
        eval.InNoWarpMask=mask;
        eval.FrameID=++frameId_;
        eval.WorldToViewMatrix=target_;
        eval.ViewToClipMatrix=proj_;
        eval.PrevRenderedWorldToViewMatrix=source_;
        eval.PrevRenderedViewToClipMatrix=proj_;
        Check(NGX_D3D12_EVALUATE_LATEWARP_EXT(l,feature_,params_,&eval),"official EvaluateLatewarp");
        Uav(l,output_.Get());'''+s[b:]
# Remove obsolete private parameter helper and unused direct evaluation.
a=s.index("    static NVSDK_NGX_Result SafeEval(")
b=s.index("    static void Barrier",a)
s=s[:a]+s[b:]
a=s.index("    void Rect(")
b=s.index("    static void View(",a)
s=s[:a]+s[b:]
assert 'p->Set("Latewarp.' not in s
assert 'NVSDK_NGX_D3D12_Latewarp_Eval_Params' in s
p.write_text(s,encoding="utf-8")
print("Official typed NGX adapter staged; compiler requires authorized SDK headers. No private-string fallback.")
