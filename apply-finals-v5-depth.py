from pathlib import Path
root=Path("fg/source")
def one(s,a,b):
    if s.count(a)!=1: raise RuntimeError("V5 depth anchor: "+a[:140]+" count="+str(s.count(a)))
    return s.replace(a,b,1)
def edit(n,f):
    p=root/n;p.write_text(f(p.read_text(encoding="utf-8")),encoding="utf-8")
(root/"jf_ai_depth.h").write_text(Path("jf_ai_depth.h").read_text(encoding="utf-8"),encoding="utf-8")
def compositor(s):
    s=one(s,'#include "jf_finals_geometry.h"','#include "jf_finals_geometry.h"\n#include "jf_ai_depth.h"')
    s=one(s,"JfNativeLatewarp native_;jf::Compute finalsDepth_,finalsMotion_;","JfNativeLatewarp native_;jf::Compute finalsDepth_,finalsMotion_;UltraMetricDepth aiDepth_;")
    s=one(s,"native_.Init(dev,queue,w_,h_,workW_,workH_);",'''native_.Init(dev,queue,w_,h_,workW_,workH_);
        wchar_t exe[MAX_PATH]{};GetModuleFileNameW(nullptr,exe,MAX_PATH);
        const auto directory=std::filesystem::path(exe).parent_path();
        if(GetPrivateProfileIntW(L"LateWarp",L"ai_depth",1,(directory/L"FrameWarp.ini").c_str())){
            try{aiDepth_.Init(dev,w_,h_,native_.Depth(),directory,Ring);}
            catch(const std::exception&){aiDepth_.Shutdown();OutputDebugStringA("FG: optional AI depth unavailable; using flow proxy.\\n");}
        }''')
    s=one(s,"void ResetHistory(){haveCache_=haveReal_=cacheIsReal_=false;worldReady_=false;native_.ResetCameraHistory();",
        "void ResetHistory(){haveCache_=haveReal_=cacheIsReal_=false;worldReady_=false;aiDepth_.Reset();native_.ResetCameraHistory();")
    s=one(s,"auto* input=cacheIsReal_?real_[index_].Get():cache_.Get();",
        """auto* input=cacheIsReal_?real_[index_].Get():cache_.Get();
        if(fresh&&real&&captureTime>0&&aiDepth_.Active())
            aiDepth_.Capture(l,input,fence,signal,captureTime,anchorX,anchorY,Read);""")
    s=one(s,"                Barrier(l,native_.Depth(),npsr,D3D12_RESOURCE_STATE_UNORDERED_ACCESS);\n                finalsDepth_.Run(l,geoIndex,&geo,workW_,workH_);\n                Barrier(l,native_.Depth(),D3D12_RESOURCE_STATE_UNORDERED_ACCESS,npsr);",
        """                const bool ai=aiDepth_.Apply(l,slot,native_.Depth(),captureTime,anchorX,anchorY);
                if(!ai){
                    Barrier(l,native_.Depth(),npsr,D3D12_RESOURCE_STATE_UNORDERED_ACCESS);
                    finalsDepth_.Run(l,geoIndex,&geo,workW_,workH_);
                    Barrier(l,native_.Depth(),D3D12_RESOURCE_STATE_UNORDERED_ACCESS,npsr);
                }""")
    return s
edit("v130_protected_warp.h",compositor)
p=Path("fg/build-v64.cmd")
s=p.read_text(encoding="utf-8")
s=one(s,' /I "."',' /I "." /I "..\\ai-runtime\\include"')
s=one(s,' /link /LTCG',' /link "..\\ai-runtime\\onnxruntime.lib" /LTCG')
p.write_text(s,encoding="utf-8")
p=Path("fg/FrameWarp.ini")
s=p.read_text(encoding="utf-8")
p.write_text(one(s,"camera_aspect_y=3","camera_aspect_y=3\n; Optional asynchronous DirectML metric depth, 0 = V4 flow proxy only.\nai_depth=1"),encoding="utf-8")
print("V5 optional asynchronous DirectML metric depth, real-only inference, stale/pose gate, V4 flow proxy fallback, existing FG and masks untouched.")
