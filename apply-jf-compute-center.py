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

# Upstream JustFlow shader, with buffer binding adaptation and optional native core.
upstream=Path("fg/justflow-original/warp.hlsl").read_text(encoding="utf-8")
compute=sub(upstream,"Texture2D<int>      rects","Buffer<int>         rects")
compute=re.sub(r"rects\[uint2\((.*?), 0\)\]",r"rects[\1]",compute)
compute=sub(compute,"uint nrects, gw, gh; };","uint nrects, gw, gh; float radius, feather; float2 outputSize; };")
compute=sub(compute,"    const float2 duv = mv.SampleLevel",'''    // Native core exits before flow sampling or extrapolation.
    const float distancePx = length((uv - 0.5) * outputSize);
    [branch] if (radius > 0 && distancePx <= radius)
    {
        dst[id.xy] = float4(src[id.xy].rgb, 1);
        return;
    }
    const float2 duv = mv.SampleLevel''')
compute=sub(compute,"    dst[id.xy] = float4(c.rgb, 1);",'''    [branch] if (radius > 0 && feather > 0 && distancePx < radius + feather)
        c = lerp(src[id.xy], c, smoothstep(radius, radius + feather, distancePx));
    dst[id.xy] = float4(c.rgb, 1);''')
Path("fg/justflow-original/warp-native-center.hlsl").write_text(compute,encoding="utf-8")

def warp(s):
    s=sub(s,"ComPtr<ID3D12PipelineState> pso_,fastPSO_;","ComPtr<ID3D12PipelineState> pso_,warpCompute_;")
    s=sub(s,"ComPtr<ID3D12DescriptorHeap> heap_;","ComPtr<ID3D12DescriptorHeap> heap_,blitHeap_;\n    ComPtr<ID3D12Resource> computed_;\n    ComPtr<ID3D12RootSignature> warpRoot_;")
    s=sub(s,'        HR(dev->CreateRootSignature(0,blob->GetBufferPointer(),blob->GetBufferSize(),IID_PPV_ARGS(&pureRoot_)),"V119 root");',
'''        D3D12_DESCRIPTOR_RANGE warpRanges[2]={range,{}};
        warpRanges[1].RangeType=D3D12_DESCRIPTOR_RANGE_TYPE_UAV;
        warpRanges[1].NumDescriptors=1;
        warpRanges[1].OffsetInDescriptorsFromTableStart=5;
        params[0].DescriptorTable={2,warpRanges};
        rs.Flags=D3D12_ROOT_SIGNATURE_FLAG_NONE;
        blob.Reset();rsError.Reset();
        HR(D3D12SerializeRootSignature(&rs,D3D_ROOT_SIGNATURE_VERSION_1,&blob,&rsError),"JustFlow compute root serialize");
        HR(dev->CreateRootSignature(0,blob->GetBufferPointer(),blob->GetBufferSize(),IID_PPV_ARGS(&warpRoot_)),"JustFlow compute root");
        range.NumDescriptors=2;
        params[0].DescriptorTable={1,&range};
        rs.Flags=D3D12_ROOT_SIGNATURE_FLAG_ALLOW_INPUT_ASSEMBLER_INPUT_LAYOUT;
        blob.Reset();rsError.Reset();
        HR(D3D12SerializeRootSignature(&rs,D3D_ROOT_SIGNATURE_VERSION_1,&blob,&rsError),"JustFlow blit root serialize");
        HR(dev->CreateRootSignature(0,blob->GetBufferPointer(),blob->GetBufferSize(),IID_PPV_ARGS(&pureRoot_)),"JustFlow blit root");''')
    s=sub(s,"hd.NumDescriptors=2*DlssExperiment::kMaxInputSets*5;","hd.NumDescriptors=2*DlssExperiment::kMaxInputSets*6;")
    s=sub(s,"hnd.ptr+=(c*DlssExperiment::kMaxInputSets+s)*5*stride_;","hnd.ptr+=(c*DlssExperiment::kMaxInputSets+s)*6*stride_;")
    s=sub(s,"        for(UINT c=0;c<2;++c) for(UINT s=0;s<DlssExperiment::kMaxInputSets;++s) {",
'''        computed_=jf::Tex(dev,w_,h_,DXGI_FORMAT_R8G8B8A8_UNORM);
        for(UINT c=0;c<2;++c) for(UINT s=0;s<DlssExperiment::kMaxInputSets;++s) {''')
    s=sub(s,"            hnd.ptr+=stride_;dev->CreateShaderResourceView(gray_[1-c].Get(),&sd,hnd);\n        }",
'''            hnd.ptr+=stride_;dev->CreateShaderResourceView(gray_[1-c].Get(),&sd,hnd);
            hnd.ptr+=stride_;jf::Uav(dev,computed_.Get(),hnd);
        }
        hd.NumDescriptors=4;
        HR(dev->CreateDescriptorHeap(&hd,IID_PPV_ARGS(&blitHeap_)),"JustFlow presentation descriptors");
        for(UINT c=0;c<2;++c){
            auto hnd=blitHeap_->GetCPUDescriptorHandleForHeapStart();hnd.ptr+=c*2*stride_;
            jf::Srv(dev,computed_.Get(),hnd);hnd.ptr+=stride_;jf::Srv(dev,color_[c].Get(),hnd);
        }''')
    blit=r"""
Texture2D<float4> generated:register(t0);
Texture2D<float4> nativeFrame:register(t1);
SamplerState samp:register(s0);
cbuffer C:register(b0){uint w,h,ww,wh;float t;uint nrects,gw,gh;float radius,feather;float2 outputSize;};
struct V{float4 p:SV_Position;float2 uv:TEXCOORD0;};
V VS(uint id:SV_VertexID){
 V o;float2 p=float2(id==2?3.0:-1.0,id==1?3.0:-1.0);
 o.p=float4(p,0,1);o.uv=float2((p.x+1)*.5,1-(p.y+1)*.5);return o;
}
float4 PS(V i):SV_Target{
 // Guarantee no generated bilinear sample bleeds into the output circle.
 [branch] if(radius>0 && length((i.uv-.5)*outputSize)<=radius)
    return float4(nativeFrame.SampleLevel(samp,i.uv,0).rgb,1);
 return generated.SampleLevel(samp,i.uv,0);
}
"""
    s,n=re.subn(r'(R"HLSL\()(.*?)(\)HLSL";)',lambda m:m[1]+blit+m[3],s,count=1,flags=re.S)
    assert n==1
    s=sub(s,"        ComPtr<ID3DBlob> vs,ps,err;",'''        static constexpr char warpShader[]=R"JFCOMPUTE('''+compute+''')JFCOMPUTE";
        ComPtr<ID3DBlob> warpCode,warpError;
        const HRESULT warpHr=D3DCompile(warpShader,sizeof(warpShader)-1,nullptr,nullptr,nullptr,"CSMain","cs_5_0",D3DCOMPILE_OPTIMIZATION_LEVEL3,0,&warpCode,&warpError);
        if(FAILED(warpHr))throw std::runtime_error(std::string("JustFlow compute shader: ")+(warpError?static_cast<const char*>(warpError->GetBufferPointer()):"compile failed"));
        D3D12_COMPUTE_PIPELINE_STATE_DESC warpDesc{};
        warpDesc.pRootSignature=warpRoot_.Get();
        warpDesc.CS={warpCode->GetBufferPointer(),warpCode->GetBufferSize()};
        HR(dev->CreateComputePipelineState(&warpDesc,IID_PPV_ARGS(&warpCompute_)),"JustFlow upstream compute PSO");
        ComPtr<ID3DBlob> vs,ps,err;''')
    a=s.index("        vs.Reset();ps.Reset();")
    b=s.index("\n    }",a)
    s=s[:a]+s[b:]
    a=s.index("        Transition(list,back,D3D12_RESOURCE_STATE_PRESENT,D3D12_RESOURCE_STATE_RENDER_TARGET);",s.index("    void Draw("))
    b=s.index("        D3D12_VIEWPORT vp",a)
    s=s[:a]+'''        struct Constants{UINT w,h,ww,wh;float t;UINT nrects,gw,gh;float radius,feather,outW,outH;};
        static_assert(sizeof(Constants)==48);
        const Constants args{w_,h_,w_,h_,horizon,jf::rectCount,w_/2,h_/2,float(jf::centerRadius),float(jf::centerFeather),float(outW),float(outH)};
        jf::Barrier(list,computed_.Get(),jf::Read,D3D12_RESOURCE_STATE_UNORDERED_ACCESS);
        list->SetPipelineState(warpCompute_.Get());list->SetComputeRootSignature(warpRoot_.Get());
        ID3D12DescriptorHeap* heaps[]={heap_.Get()};list->SetDescriptorHeaps(1,heaps);
        auto handle=heap_->GetGPUDescriptorHandleForHeapStart();handle.ptr+=(color*DlssExperiment::kMaxInputSets+set)*6*stride_;
        list->SetComputeRootDescriptorTable(0,handle);
        list->SetComputeRoot32BitConstants(1,12,&args,0);
        list->Dispatch((w_+7)/8,(h_+7)/8,1);
        jf::Barrier(list,computed_.Get(),D3D12_RESOURCE_STATE_UNORDERED_ACCESS,jf::Read);
        Transition(list,back,D3D12_RESOURCE_STATE_PRESENT,D3D12_RESOURCE_STATE_RENDER_TARGET);
        list->SetPipelineState(pso_.Get());list->SetGraphicsRootSignature(pureRoot_.Get());
        heaps[0]=blitHeap_.Get();list->SetDescriptorHeaps(1,heaps);
        handle=blitHeap_->GetGPUDescriptorHandleForHeapStart();handle.ptr+=color*2*stride_;
        list->SetGraphicsRootDescriptorTable(0,handle);
        list->SetGraphicsRoot32BitConstants(1,12,&args,0);
'''+s[b:]
    return s
edit("v117_extrapolation.h",warp)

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
print("Original JustFlow compute dispatch and native center controls applied.")
