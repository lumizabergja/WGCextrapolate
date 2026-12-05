from pathlib import Path
import re
root=Path("fg/source")
def sub(s,a,b):
    assert s.count(a)==1, "anchor mismatch: "+a[:100]
    return s.replace(a,b,1)
def edit(name,f):
    p=root/name
    p.write_text(f(p.read_text(encoding="utf-8")),encoding="utf-8")

def settings(s):
    return sub(s,"inline UINT rectCount=0;","inline UINT rectCount=0;\ninline UINT centerRadius=0,centerFeather=0;")
edit("jf_original.h",settings)

# Retain the original-protection raster algorithm and all existing motion
# history/scheduling.  Only add a native path and an outer transition.
def warp(s):
    s=sub(s,"float2 srcSize;float4 unused;","float2 srcSize;float2 outputSize;float radius;float feather;")
    s=sub(s," const float2 duv=mv.SampleLevel(samp,uv,0)*motionInv;",''' const float distancePx=length(i.p.xy-0.5*outputSize);
 [branch] if(radius>0 && distancePx<=radius)
     return float4(src.SampleLevel(samp,uv,0).rgb,1);
 const float2 duv=mv.SampleLevel(samp,uv,0)*motionInv;''')
    s=sub(s," return float4(c.rgb,1);\n}\n)HLSL",''' [branch] if(radius>0 && feather>0 && distancePx<radius+feather)
     c=lerp(src.SampleLevel(samp,uv,0),c,smoothstep(radius,radius+feather,distancePx));
 return float4(c.rgb,1);
}
)HLSL''')
    s=sub(s,"float(w_),float(h_),0,0,0,0};","float(w_),float(h_),float(outW),float(outH),float(jf::centerRadius),float(jf::centerFeather)};")
    return s
edit("v117_extrapolation.h",warp)

# Final compositor already has a retained original real image at t1.
# Restore the center directly from that image AFTER NGX, not from NGX's mask.
# No extra texture allocation, copies, or dispatch on the disabled path.
def late(s):
    s=sub(s,"Texture2D<float4> nativeWarp:register(t5);",'''Texture2D<float4> nativeWarp:register(t5);
Texture2D<float4> realNow:register(t1);
cbuffer P:register(b0){float2 delta;float2 history;float2 tanHalf;float historyValid;float generated;float2 pixel;float2 realDelta;float flowIndex;float radius;float feather;float unused;};''')
    s=sub(s,"float4 PSNative(V i):SV_Target{return nativeWarp.SampleLevel(bilinear,i.uv,0);}",'''float4 PSNative(V i):SV_Target{
    [branch] if(radius>0){
        float distancePx=length((i.uv-.5)/pixel);
        [branch] if(distancePx<=radius)
            return realNow.Load(int3(int2(i.p.xy),0));
        [branch] if(feather>0 && distancePx<radius+feather){
            float4 base=realNow.Load(int3(int2(i.p.xy),0));
            return lerp(base,nativeWarp.SampleLevel(bilinear,i.uv,0),smoothstep(radius,radius+feather,distancePx));
        }
    }
    return nativeWarp.SampleLevel(bilinear,i.uv,0);
}''')
    s=sub(s,"        if(real)haveReal_=true;\n        auto* input=",'''        if(real)haveReal_=true;
        // The last unwarped real image is valid after the first real submission.
        p.keyG=haveReal_?float(jf::centerRadius):0.f;
        p.keyB=float(jf::centerFeather);
        auto* input=''')
    # Rects are applied after PSNative. Prevent any copy from overriding the
    # native disk. Rects outside the disk retain the original behavior.
    s=sub(s,"                    if(x<x1&&y<y1){D3D12_BOX box{x,y,0,x1,y1,1};l->CopyTextureRegion(&dst,x,y,0,&src,&box);}",'''                    if(x<x1&&y<y1){
                        auto copyBox=[&](UINT left,UINT top,UINT right,UINT bottom){
                            if(left<right&&top<bottom){D3D12_BOX box{left,top,0,right,bottom,1};l->CopyTextureRegion(&dst,left,top,0,&src,&box);}
                        };
                        if(p.keyG<=0)copyBox(x,y,x1,y1);
                        else {
                            const double cx=double(w_)*.5,cy=double(h_)*.5,r=p.keyG;
                            if(double(x1)<=cx-r||double(x)>=cx+r||double(y1)<=cy-r||double(y)>=cy+r)
                                copyBox(x,y,x1,y1);
                            else {
                                for(UINT row=y;row<y1;++row){
                                    const double dy=double(row)+.5-cy;
                                    if(std::abs(dy)>r){copyBox(x,row,x1,row+1);continue;}
                                    const double span=std::sqrt(std::max(0.,r*r-dy*dy));
                                    const UINT left=UINT(std::clamp(std::ceil(cx-span-.5),0.,double(w_)));
                                    const UINT right=UINT(std::clamp(std::floor(cx+span-.5)+1.,0.,double(w_)));
                                    copyBox(x,row,std::min(x1,left),row+1);
                                    copyBox(std::max(x,right),row,x1,row+1);
                                }
                            }
                        }
                    }''')
    return s
edit("v130_protected_warp.h",late)


# Native disk is never supplied to the NGX color input. Keep the original
# real-frame texture separately and give NGX a dedicated world-only surface.
# Use a nearby exterior sample rather than a black hole when possible.
def separate(s):
    s=sub(s,"JfNativeLatewarp native_;","JfNativeLatewarp native_;ComPtr<ID3D12Resource> worldOnly_;ComPtr<ID3D12PipelineState> sanitizePso_;")
    s=sub(s,"Texture2D<float4> realNow:register(t1);","Texture2D<float4> picture:register(t0);\nTexture2D<float4> realNow:register(t1);")
    s=sub(s,")V130\";",'''float4 PSSanitize(V i):SV_Target{
    const float2 extent=1.0/pixel;
    const float2 d=i.p.xy-extent*0.5;
    const float dist=length(d);
    [branch] if(dist<=radius){
        const float2 dir=dist>0.001?d/dist:float2(1,0);
        const float2 q=extent*0.5+dir*(radius+max(2.0,feather+2.0));
        // Never clamp to a location that could be inside the protected disk.
        [branch] if(all(q>=1.0)&&all(q<=extent-1.0))
            return picture.Load(int3(int2(q),0));
        return float4(0,0,0,1);
    }
    return picture.Load(int3(int2(i.p.xy),0));
}
)V130";''')
    s=sub(s,"D3D12_DESCRIPTOR_HEAP_DESC rh{};rh.Type=D3D12_DESCRIPTOR_HEAP_TYPE_RTV;rh.NumDescriptors=2;",
      "D3D12_DESCRIPTOR_HEAP_DESC rh{};rh.Type=D3D12_DESCRIPTOR_HEAP_TYPE_RTV;rh.NumDescriptors=jf::centerRadius?3:2;")
    s=sub(s,"rstride_=dev->GetDescriptorHandleIncrementSize(rh.Type);",
'''rstride_=dev->GetDescriptorHandleIncrementSize(rh.Type);
        if(jf::centerRadius){
            auto worldDesc=colorDesc;worldDesc.Flags=D3D12_RESOURCE_FLAG_ALLOW_RENDER_TARGET;
            HR(dev->CreateCommittedResource(&hp,D3D12_HEAP_FLAG_NONE,&worldDesc,Read,nullptr,IID_PPV_ARGS(&worldOnly_)),"Native disk separated world surface");
            dev->CreateRenderTargetView(worldOnly_.Get(),nullptr,MaskRtv(2));
        }''')
    s=sub(s,'pso("PSNative",desc.Format,nativeComposite_);','pso("PSNative",desc.Format,nativeComposite_);if(worldOnly_)pso("PSSanitize",desc.Format,sanitizePso_);')
    s=sub(s,"            Barrier(l,input,Read,npsr);\n            native_.Evaluate(l,input,mask,p.dx,p.dy,p.tanX,p.tanY);\n            if(mask)Barrier(l,mask,npsr,Read);\n            Barrier(l,input,npsr,Read);",
'''            ID3D12Resource* ngxColor=input;
            if(worldOnly_ && p.keyG>0.f){
                Barrier(l,worldOnly_.Get(),Read,D3D12_RESOURCE_STATE_RENDER_TARGET);
                draw(sanitizePso_.Get(),(cacheIsReal_?4:0)+index_,MaskRtv(2));
                Barrier(l,worldOnly_.Get(),D3D12_RESOURCE_STATE_RENDER_TARGET,Read);
                ngxColor=worldOnly_.Get();
            }
            Barrier(l,ngxColor,Read,npsr);
            native_.Evaluate(l,ngxColor,mask,p.dx,p.dy,p.tanX,p.tanY);
            if(mask)Barrier(l,mask,npsr,Read);
            Barrier(l,ngxColor,npsr,Read);''')
    return s
edit("v130_protected_warp.h",separate)

# Persist numeric inputs in the same INI read by both parent and GPU process.
def ui(s):
    s=sub(s,"IDC_JF_LATEWARP=109","IDC_JF_LATEWARP=109, IDC_JF_RADIUS=110, IDC_JF_FEATHER=111")
    s=sub(s,"600, 398, nullptr, nullptr, instance_, nullptr);","600, 466, nullptr, nullptr, instance_, nullptr);")
    s=sub(s,"    jf::LoadRects(mouseIni);",'''    jf::LoadRects(mouseIni);
    jf::centerRadius=std::min<UINT>(8192,GetPrivateProfileIntW(L"ui",L"center_native_radius",0,mouseIni.c_str()));
    jf::centerFeather=std::min<UINT>(8192,GetPrivateProfileIntW(L"ui",L"center_native_feather",0,mouseIni.c_str()));''')
    s=sub(s,'    CreateWindowW(L"BUTTON",L"Start",WS_CHILD|WS_VISIBLE|BS_OWNERDRAW,',
'''    label(L"Native center radius (px)",18,158,263,22);
    label(L"Outer feather (px)",297,158,263,22);
    auto radius=CreateWindowW(L"EDIT",std::to_wstring(jf::centerRadius).c_str(),WS_CHILD|WS_VISIBLE|WS_BORDER|WS_TABSTOP|ES_NUMBER|ES_AUTOHSCROLL,
        18,182,263,30,control_,reinterpret_cast<HMENU>(IDC_JF_RADIUS),instance_,nullptr);
    auto feather=CreateWindowW(L"EDIT",std::to_wstring(jf::centerFeather).c_str(),WS_CHILD|WS_VISIBLE|WS_BORDER|WS_TABSTOP|ES_NUMBER|ES_AUTOHSCROLL,
        297,182,263,30,control_,reinterpret_cast<HMENU>(IDC_JF_FEATHER),instance_,nullptr);
    SendMessageW(radius,EM_SETLIMITTEXT,4,0);SendMessageW(feather,EM_SETLIMITTEXT,4,0);
    CreateWindowW(L"BUTTON",L"Start",WS_CHILD|WS_VISIBLE|BS_OWNERDRAW,''')
    s=sub(s,"18,163,263,34,control_","18,231,263,34,control_")
    s=sub(s,"297,163,263,34,control_","297,231,263,34,control_")
    s=sub(s,'label(L"Status / error",18,211,542,24);','label(L"Status / error",18,279,542,24);')
    s=sub(s,"18,239,542,98,control_","18,307,542,98,control_")
    s=sub(s,"        StartEngineProcess(target,static_cast<UINT>(selectedMultiplier));",'''        BOOL radiusOk=FALSE,featherOk=FALSE;
        const UINT radius=GetDlgItemInt(control_,IDC_JF_RADIUS,&radiusOk,FALSE);
        const UINT feather=GetDlgItemInt(control_,IDC_JF_FEATHER,&featherOk,FALSE);
        if(!radiusOk||!featherOk||radius>8192||feather>8192){
            SetWindowTextW(status_,L"Radius and feather must be integers between 0 and 8192.");return;
        }
        wchar_t exePath[MAX_PATH]{};GetModuleFileNameW(nullptr,exePath,MAX_PATH);
        const auto ini=std::filesystem::path(exePath).parent_path()/L"FrameWarp.ini";
        if(!WritePrivateProfileStringW(L"ui",L"center_native_radius",std::to_wstring(radius).c_str(),ini.c_str())||
           !WritePrivateProfileStringW(L"ui",L"center_native_feather",std::to_wstring(feather).c_str(),ini.c_str())){
            SetWindowTextW(status_,L"Could not save native center settings.");return;
        }
        jf::centerRadius=radius;jf::centerFeather=feather;
        StartEngineProcess(target,static_cast<UINT>(selectedMultiplier));''')
    for value in ("FALSE","TRUE"):
        anchor="EnableWindow(GetDlgItem(control_, IDC_MULTIPLIER), "+value+");"
        s=s.replace(anchor,anchor+"EnableWindow(GetDlgItem(control_,IDC_JF_RADIUS),"+value+");EnableWindow(GetDlgItem(control_,IDC_JF_FEATHER),"+value+");")
    return s
edit("main.cpp",ui)
p=Path("fg/FrameWarp.ini")
s=p.read_text(encoding="utf-8")
s=sub(s,"[ui]\n","[ui]\ncenter_native_radius=0\ncenter_native_feather=0\n")
p.write_text(s,encoding="utf-8")
print("Original Protection raster engine + native center before and after LateWarp applied.")
