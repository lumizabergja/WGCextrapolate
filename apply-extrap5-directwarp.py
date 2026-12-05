from pathlib import Path
import re
p=Path("fg/source/v117_extrapolation.h")
s=p.read_text(encoding="utf-8")
def replace(a,b):
    global s
    if s.count(a)!=1:raise RuntimeError("DirectWarp anchor mismatch: "+a[:120])
    s=s.replace(a,b)
def span(a,b,repl):
    global s
    if s.count(a)!=1 or s.count(b)!=1:raise RuntimeError("DirectWarp span anchor mismatch: "+a[:80])
    x=s.index(a);y=s.index(b,x)
    s=s[:x]+repl+s[y:]
m=list(re.finditer(r'(static constexpr char shader\[\]=R"HLSL\()(.*?)(\)HLSL";)',s,re.S))
if len(m)!=1 or "Extrap4 Grid4" not in m[0].group(2):raise RuntimeError("Expected Grid4 patch first")
m=m[0]
s=s[:m.start(2)]+"\n"+Path("extrap5-directwarp.hlsl").read_text(encoding="utf-8")+s[m.end(2):]
replace("ComPtr<ID3D12RootSignature> pureRoot_,convertRoot_;\n    ComPtr<ID3D12PipelineState> convertPSO_;\n    ComPtr<ID3D12DescriptorHeap> convertHeap_;","ComPtr<ID3D12RootSignature> pureRoot_;")
span("    static constexpr D3D12_RESOURCE_STATES kFlowRead=","    UINT stride_","")
span("        D3D12_FEATURE_DATA_FORMAT_SUPPORT support{DXGI_FORMAT_R16G16_FLOAT};","        D3D12_DESCRIPTOR_HEAP_DESC hd{}", """        // GPU-only packed snapshots keep NVOFA producer slots recyclable.
        // Buffers promote from COMMON and decay after ExecuteCommandLists.
        D3D12_RESOURCE_DESC md{};
        md.Dimension=D3D12_RESOURCE_DIMENSION_BUFFER;
        md.Width=UINT64(flowW_)*flowH_*4;md.Height=1;md.DepthOrArraySize=1;md.MipLevels=1;
        md.Format=DXGI_FORMAT_UNKNOWN;md.SampleDesc.Count=1;md.Layout=D3D12_TEXTURE_LAYOUT_ROW_MAJOR;
        for(auto& f:flowHistory_) HR(dev->CreateCommittedResource(&hp,D3D12_HEAP_FLAG_NONE,&md,
            D3D12_RESOURCE_STATE_COMMON,nullptr,IID_PPV_ARGS(&f)),"DirectWarp packed history");
        D3D12_SHADER_RESOURCE_VIEW_DESC raw{};
        raw.ViewDimension=D3D12_SRV_DIMENSION_BUFFER;raw.Format=DXGI_FORMAT_R32_TYPELESS;
        raw.Shader4ComponentMapping=D3D12_DEFAULT_SHADER_4_COMPONENT_MAPPING;
        raw.Buffer.NumElements=flowW_*flowH_;raw.Buffer.Flags=D3D12_BUFFER_SRV_FLAG_RAW;
""")
replace("hnd.ptr+=stride_;sd.Format=DXGI_FORMAT_R16G16_FLOAT;dev->CreateShaderResourceView(flowHistory_[c].Get(),&sd,hnd);","hnd.ptr+=stride_;dev->CreateShaderResourceView(flowHistory_[c].Get(),&raw,hnd);")
replace("hnd.ptr+=stride_;sd.Format=DXGI_FORMAT_R16G16_FLOAT;dev->CreateShaderResourceView(flowHistory_[1-c].Get(),&sd,hnd);","hnd.ptr+=stride_;dev->CreateShaderResourceView(flowHistory_[1-c].Get(),&raw,hnd);")
span("        // Immutable descriptor table per source flow slot and destination history index.","        static constexpr char shader[]=R\"HLSL(","")
span("        const UINT offset=(slot*2+index)*2;","    }\n    void Draw(", """        // Producer completion and destination reader fences are managed by the
        // unchanged scheduler. Both buffers are COMMON at submission.
        list->CopyBufferRegion(dst,0,motion,0,UINT64(flowW_)*flowH_*4);
""")
replace("constexpr UINT spacing=4;\n            const UINT columns=(w_+spacing-1)/spacing,rows=(h_+spacing-1)/spacing;","const UINT columns=flowW_+1,rows=flowH_+1;")
if any(x in s for x in ("convertPSO_","convertHeap_","kFlowRead","convertShader")):raise RuntimeError("Unexpected leftover conversion objects")
p.write_text(s,encoding="utf-8")
print("DirectWarp: packed snapshots, no conversion dispatch, one raw flow read per mesh vertex")
