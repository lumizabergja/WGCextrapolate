from pathlib import Path
root=Path("fg/source")
assets=Path("fg/justflow-original")
def one(s,a,b):
    if s.count(a)!=1: raise RuntimeError("V14 flat depth anchor: "+a[:150]+" count="+str(s.count(a)))
    return s.replace(a,b,1)
def edit(p,f):
    p.write_text(f(p.read_text(encoding="utf-8")),encoding="utf-8")
# Fixed at session startup. 0 = constant depth, 1 = validated AI over
# constant depth, 2 = legacy V13 flow proxy plus optional AI overlay.
# The flat buffer is the same .9995 non-inverted depth originally
# uploaded by JustFlow on feature creation. Never touch it in mode 0.
def compositor(s):
    s=one(s,"UltraMetricDepth aiDepth_;","UltraMetricDepth aiDepth_;UINT depthMode_=0;")
    s=one(s,'if(GetPrivateProfileIntW(L"LateWarp",L"ai_depth",1,(directory/L"FrameWarp.ini").c_str())){',
          '''depthMode_=std::min<UINT>(2,GetPrivateProfileIntW(L"LateWarp",L"depth_mode",0,(directory/L"FrameWarp.ini").c_str()));
        if(depthMode_!=0&&GetPrivateProfileIntW(L"LateWarp",L"ai_depth",1,(directory/L"FrameWarp.ini").c_str())){''')
    s=one(s,"FG: optional AI depth unavailable; using flow proxy.","FG: optional AI depth unavailable; using selected fallback depth.")
    s=one(s,"finalsDepth_.Init(dev,jf::finalsDepth,12,2);","if(depthMode_!=0)finalsDepth_.Init(dev,jf::finalsDepth,13,2);")
    s=one(s,"finalsDepth_.Bind(dev,i,i?flow1:flow0,native_.Depth());",
          "if(depthMode_!=0)finalsDepth_.Bind(dev,i,i?flow1:flow0,native_.Depth());")
    s=one(s,"UINT mw,mh,mode;float cx,cy;} geo{","UINT mw,mh,mode;float cx,cy;UINT depthMode;} geo{")
    s=one(s,"maskW_,maskH_,jf::protectionMode,cameraX,cameraY};",
          "maskW_,maskH_,jf::protectionMode,cameraX,cameraY,depthMode_};")
    s=one(s,"static_assert(sizeof(geo)==12*sizeof(float));","static_assert(sizeof(geo)==13*sizeof(float));")
    s=one(s,"                Barrier(l,native_.Depth(),npsr,D3D12_RESOURCE_STATE_UNORDERED_ACCESS);\n                finalsDepth_.Run(l,geoIndex,&geo,workW_,workH_);\n                Barrier(l,native_.Depth(),D3D12_RESOURCE_STATE_UNORDERED_ACCESS,npsr);\n                const bool depthApplied=aiDepth_.Apply(l,slot,native_.Depth(),captureTime,anchorX,anchorY,p.tanX,p.tanY,signal);",
          """                bool depthApplied=false;
                if(depthMode_!=0){
                    Barrier(l,native_.Depth(),npsr,D3D12_RESOURCE_STATE_UNORDERED_ACCESS);
                    finalsDepth_.Run(l,geoIndex,&geo,workW_,workH_);
                    Barrier(l,native_.Depth(),D3D12_RESOURCE_STATE_UNORDERED_ACCESS,npsr);
                    depthApplied=aiDepth_.Apply(l,slot,native_.Depth(),captureTime,anchorX,anchorY,p.tanX,p.tanY,signal);
                }""")
    return s
# depthMode_ must be loaded before the depth pipeline Init (which follows
# the AI init block in the inherited source).
edit(root/"v130_protected_warp.h",compositor)
def depth(s):
    s=one(s,"uint mw,mh,mode;float cx,cy;};","uint mw,mh,mode;float cx,cy;uint depthMode;};")
    return one(s," if(id.x>=ww||id.y>=wh)return;",
          " if(id.x>=ww||id.y>=wh)return;\n if(depthMode==1){dst[id.xy]=.9995;return;}")
edit(assets/"finals-depth.hlsl",depth)
def geom(s):
    a=s.index('R"FDEPTH(')+len('R"FDEPTH(');b=s.index(')FDEPTH";',a)
    return s[:a]+depth(s[a:b])+s[b:]
edit(root/"jf_finals_geometry.h",geom)
edit(Path("fg/FrameWarp.ini"),lambda s:one(s,"; Optional asynchronous DirectML metric depth, 0 = V4 flow proxy only.\nai_depth=1",
    "; Depth mode: 0 = pure flat (no AI or depth compute), 1 = AI over flat fallback,\n; 2 = legacy V13 flow proxy and optional AI. Restart FG after changing.\ndepth_mode=0\n; AI enable switch applies only to modes 1 and 2.\nai_depth=1"))
# Confirm actual constant used by native resource initialization.
s=(root/"justflow-native-latewarp.h").read_text(encoding="utf-8")
assert "float farDepth=.9995f;" in s and 'p->Set("Latewarp.DepthInverted",0u)' in s
print("V14 default flat depth: original uniform native .9995 buffer; no AI inference, no depth dispatch. Optional hybrid AI-over-flat or legacy V13 mode.")
