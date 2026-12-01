from pathlib import Path
root=Path("fg")
main=root/"source/main.cpp"
s=main.read_text(encoding="utf-8-sig")
def change(a,b,count=1):
    global s
    n=s.count(a)
    if n<count:
        raise RuntimeError(f"Unexpected UltraLite baseline: {a[:100]} ({n})")
    s=s.replace(a,b,count)
change('#include "pre_fg_warp.h"', '#include "pre_fg_warp.h"\n#include "ultra_native_framewarp.h"')
change("IDC_DYNAMIC_TARGET=108","IDC_DYNAMIC_TARGET=108, IDC_NATIVE_FRAMEWARP=109")
change("static constexpr bool frameWarpEnabled_=false;","bool nativeWarp_=false;\n    static constexpr bool frameWarpEnabled_=false;")
# Add resource lifetime to worker-owned DX12 state; no allocation if unchecked.
change("    PreFgWarp latewarp;", "    PreFgWarp latewarp;\n    UltraNativeFrameWarp experimentalWarp;")
change("|| warp!=0 || grid!=4)", "|| warp>1 || grid!=4)")
change("engineDynamicTarget_=dynamicTarget;", "engineDynamicTarget_=dynamicTarget;\n        nativeWarp_=warp!=0;")
change("600, 398, nullptr", "600, 431, nullptr")
change('    CreateWindowW(L"BUTTON",L"Start",WS_CHILD|WS_VISIBLE|BS_OWNERDRAW,', '''    HWND fw=CreateWindowW(L"BUTTON",L"Reflex 2 / Native Frame Warp (experimental)",WS_CHILD|WS_VISIBLE|BS_AUTOCHECKBOX,
        18,154,542,29,control_,reinterpret_cast<HMENU>(IDC_NATIVE_FRAMEWARP),instance_,nullptr);
    SendMessageW(fw,BM_SETCHECK,nativeWarp_?BST_CHECKED:BST_UNCHECKED,0);
    CreateWindowW(L"BUTTON",L"Start",WS_CHILD|WS_VISIBLE|BS_OWNERDRAW,''')
change("18,163,263,34","18,196,263,34")
change("297,163,263,34","297,196,263,34")
change('label(L"Status / error",18,211,542,24);','label(L"Status / error",18,244,542,24);')
change("18,239,542,98","18,272,542,98")
change('std::to_wstring(dynamicTargetFps_)+L" 0 4 "+engineStopEventName_', 'std::to_wstring(dynamicTargetFps_)+L" "+std::to_wstring(nativeWarp_?1u:0u)+L" 4 "+engineStopEventName_')
change("    nvofGrid_=4; // Turing: 4x4 FAST only.", '''    nativeWarp_=SendDlgItemMessageW(control_,IDC_NATIVE_FRAMEWARP,BM_GETCHECK,0,0)==BST_CHECKED;
    if(nativeWarp_ && multiplier_==1) {
        SetWindowTextW(status_,L"Experimental native Frame Warp requires 2x-6x or Dynamic. Off remains the original native-only path.");
        return;
    }
    if(nativeWarp_) {
        wchar_t exe[MAX_PATH]{};
        if(!GetModuleFileNameW(nullptr,exe,MAX_PATH) || !std::filesystem::is_regular_file(std::filesystem::path(exe).parent_path()/L"nvngx_latewarp.dll")) {
            SetWindowTextW(status_,L"Native Frame Warp unavailable: put nvngx_latewarp.dll beside FG.exe.");
            return;
        }
    }
    nvofGrid_=4; // Turing: 4x4 FAST only.''')
# Disable/re-enable the toggle together with Start to avoid live changes.
s=s.replace("EnableWindow(GetDlgItem(control_, IDC_START), FALSE);","EnableWindow(GetDlgItem(control_, IDC_START), FALSE);\n    EnableWindow(GetDlgItem(control_, IDC_NATIVE_FRAMEWARP), FALSE);")
s=s.replace("EnableWindow(GetDlgItem(control_, IDC_START), TRUE);","EnableWindow(GetDlgItem(control_, IDC_START), TRUE);\n    EnableWindow(GetDlgItem(control_, IDC_NATIVE_FRAMEWARP), TRUE);")
change("reflexTiming_ = gPresenterReflex?1u:0u;","reflexTiming_ = (gPresenterReflex||nativeWarp_)?1u:0u;")
change("if(v130WarpEnabled_ || (frameWarpEnabled_ && gDedicatedMouseThread) || v118Mouse)","if(nativeWarp_ || v130WarpEnabled_ || (frameWarpEnabled_ && gDedicatedMouseThread) || v118Mouse)")
change("desc.BufferUsage = DXGI_USAGE_RENDER_TARGET_OUTPUT;","desc.BufferUsage = DXGI_USAGE_RENDER_TARGET_OUTPUT;\n        if(nativeWarp_)desc.BufferUsage|=DXGI_USAGE_SHADER_INPUT;")
change("            if(v130WarpEnabled_)d.v130Warp.Init",'''            if(nativeWarp_) {
                wchar_t exe[MAX_PATH]{};
                if(!GetModuleFileNameW(nullptr,exe,MAX_PATH))throw std::runtime_error("Native Frame Warp: executable path unavailable");
                d.experimentalWarp.Init(d.device.Get(),d.queue.Get(),d.width,d.height,std::filesystem::path(exe).parent_path());
            }
            if(v130WarpEnabled_)d.v130Warp.Init''')
change("                // V128: final latest-frame arbitration, even if NvOFA has already started.",'''                if(nativeWarp_) {
                    const auto pending=d.experimentalWarp.Pending(d.swapchain->GetCurrentBackBufferIndex(),d.frameFence->GetCompletedValue());
                    if(pending){waitProgress(nullptr,d.frameFence.Get(),pending,1);continue;}
                }
                // V128: final latest-frame arbitration, even if NvOFA has already started.''')
change("                // Anchor pacing to the actual Present call, not its potentially delayed return.",'''                // NGX registration/late camera evaluation occurs only on a captured real
                // frame. Never feed a generated frame into the native feature's history.
                if(nativeWarp_ && real) {
                    const auto poseTime=std::max<LONGLONG>(1,timestamp-LONGLONG(gV131PoseAgeMs*double(freq)/1000.0));
                    const UINT64 warpDone=d.nextAllocatorFenceValue++;
                    d.experimentalWarp.Submit(d.queue.Get(),d.frameFence.Get(),warpDone,frame,d.backBuffers[frame].Get(),
                        d.cachedBackbufferRtvs[frame],poseTime,&SampleUltraNativeCamera,v130Aspect,
                        gCameraVerticalFovDegrees,gCameraHorizontalFovDegrees);
                    lastGpuDone=warpDone;
                }
                // Anchor pacing to the actual Present call, not its potentially delayed return.''')
change("struct CaptureState {",'''// A rotation-only safety clamp limits extrapolation at large mouse turns.
std::pair<float,float> SampleUltraNativeCamera(LONGLONG ticks) {
    auto p=SampleLateMouseCamera(ticks);
    return {std::clamp(p.first,-0.12f,0.12f),std::clamp(p.second,-0.12f,0.12f)};
}
struct CaptureState {''')
change("    d.motionAlign.Shutdown();\n    d.latewarp.Shutdown();","    d.experimentalWarp.Shutdown();\n    d.motionAlign.Shutdown();\n    d.latewarp.Shutdown();")
main.write_text(s,encoding="utf-8")
(root/"source/ultra_native_framewarp.h").write_text(Path("ultra_native_framewarp.h").read_text(encoding="utf-8"),encoding="utf-8")
(root/"REFLEX2-EXPERIMENTAL.txt").write_text(Path("REFLEX2-EXPERIMENTAL.txt").read_text(encoding="utf-8"),encoding="utf-8")
# Preserve old build output name for CI; add instructions to the source archive.
print("UltraLite native NGX final-present experiment applied. Frame Warp default OFF.")

from pathlib import Path
p=Path('fg/source/ultra_native_framewarp.h')
s=p.read_text().replace('Ptr<ID3D12PipelineState> blit_;','Ptr<ID3D12PipelineState> blit_, generated_;\n    D3D12_GPU_DESCRIPTOR_HANDLE predictedSrv_{};')
s=s.replace('dh.NumDescriptors=1;dh.Flags','dh.NumDescriptors=2;dh.Flags')
start=s.index('        D3D12_ROOT_PARAMETER param')
end=s.index('        Ptr<ID3DBlob>',start)
s=s[:start]+'''        D3D12_ROOT_PARAMETER params[2]{};
        params[0].ParameterType=D3D12_ROOT_PARAMETER_TYPE_DESCRIPTOR_TABLE;
        params[0].DescriptorTable={1,&range};params[0].ShaderVisibility=D3D12_SHADER_VISIBILITY_PIXEL;
        params[1].ParameterType=D3D12_ROOT_PARAMETER_TYPE_32BIT_CONSTANTS;
        params[1].Constants={0,0,6};params[1].ShaderVisibility=D3D12_SHADER_VISIBILITY_PIXEL;
        D3D12_STATIC_SAMPLER_DESC sampler{};
        sampler.Filter=D3D12_FILTER_MIN_MAG_LINEAR_MIP_POINT;
        sampler.AddressU=sampler.AddressV=sampler.AddressW=D3D12_TEXTURE_ADDRESS_MODE_CLAMP;
        sampler.MaxAnisotropy=1;sampler.ComparisonFunc=D3D12_COMPARISON_FUNC_ALWAYS;
        sampler.ShaderVisibility=D3D12_SHADER_VISIBILITY_PIXEL;
        D3D12_ROOT_SIGNATURE_DESC rs{};rs.NumParameters=2;rs.pParameters=params;
        rs.NumStaticSamplers=1;rs.pStaticSamplers=&sampler;
        rs.Flags=D3D12_ROOT_SIGNATURE_FLAG_ALLOW_INPUT_ASSEMBLER_INPUT_LAYOUT;
'''+s[end:]
pos=s.index(')SHADER"')
s=s[:pos]+'''SamplerState linearClamp : register(s0);
cbuffer Camera : register(b0){float2 angle;float2 tanHalf;float2 invSize;};
float4 PSGenerated(float4 pos:SV_Position):SV_Target {
    float2 uv=pos.xy*invSize;
    float2 center=(uv-.5)*float2(invSize.y/invSize.x,1);
    float4 base=Warped.Load(int3(int2(pos.xy),0));
    if(uv.y<=.055 || uv.y>=.88 || dot(center,center)<=.005*.005)return base;
    float3 ray=float3((2*uv-1)*tanHalf,1);
    float sy,cy,sp,cp;sincos(angle.x,sy,cy);sincos(angle.y,sp,cp);
    ray=float3(cy*ray.x+sy*ray.z,ray.y,cy*ray.z-sy*ray.x);
    ray=float3(ray.x,cp*ray.y+sp*ray.z,cp*ray.z-sp*ray.y);
    float2 q=.5+.5*ray.xy/(max(.05,ray.z)*tanHalf);
    float2 qc=(q-.5)*float2(invSize.y/invSize.x,1);
    if(any(q<0)||any(q>1)||q.y<=.055||q.y>=.88||dot(qc,qc)<=.005*.005)return base;
    return Warped.SampleLevel(linearClamp,q,0);
}
'''+s[pos:]
pos=s.index('\n    }\n    UINT64 Pending')
s=s[:pos]+'''
        ps.Reset();error.Reset();
        Check(D3DCompile(shader,sizeof(shader)-1,nullptr,nullptr,nullptr,"PSGenerated","ps_5_0",D3DCOMPILE_OPTIMIZATION_LEVEL3,0,&ps,&error),"generated correction shader");
        p.PS={ps->GetBufferPointer(),ps->GetBufferSize()};
        Check(dev->CreateGraphicsPipelineState(&p,IID_PPV_ARGS(&generated_)),"generated correction pipeline");
    }
    void BindPrediction(ID3D12Device* dev,ID3D12Resource* prediction) {
        const auto stride=dev->GetDescriptorHandleIncrementSize(D3D12_DESCRIPTOR_HEAP_TYPE_CBV_SRV_UAV);
        auto cpu=sampleHeap_->GetCPUDescriptorHandleForHeapStart();cpu.ptr+=stride;
        predictedSrv_=sampleHeap_->GetGPUDescriptorHandleForHeapStart();predictedSrv_.ptr+=stride;
        dev->CreateShaderResourceView(prediction,nullptr,cpu);
    }
    void DrawPrediction(ID3D12CommandQueue* queue,UINT index,UINT64 done,ID3D12Resource* prediction,
                        ID3D12Resource* back,D3D12_CPU_DESCRIPTOR_HANDLE rtv,float yaw,float pitch,float tanX,float tanY) {
        auto& slot=slots_.at(index);
        auto* l=slot.list.Get();
        Check(slot.alloc->Reset(),"generated allocator");Check(l->Reset(slot.alloc.Get(),generated_.Get()),"generated list");
        Barrier(l,prediction,D3D12_RESOURCE_STATE_COMMON,D3D12_RESOURCE_STATE_PIXEL_SHADER_RESOURCE);
        Barrier(l,back,D3D12_RESOURCE_STATE_PRESENT,D3D12_RESOURCE_STATE_RENDER_TARGET);
        ID3D12DescriptorHeap* heaps[]={sampleHeap_.Get()};
        l->SetDescriptorHeaps(1,heaps);l->SetGraphicsRootSignature(root_.Get());
        l->SetGraphicsRootDescriptorTable(0,predictedSrv_);
        const float args[]={yaw,pitch,tanX,tanY,1.f/w_,1.f/h_};
        l->SetGraphicsRoot32BitConstants(1,6,args,0);
        const D3D12_VIEWPORT vp{0,0,float(w_),float(h_),0,1};const D3D12_RECT rect{0,0,LONG(w_),LONG(h_)};
        l->RSSetViewports(1,&vp);l->RSSetScissorRects(1,&rect);
        l->OMSetRenderTargets(1,&rtv,FALSE,nullptr);l->IASetPrimitiveTopology(D3D_PRIMITIVE_TOPOLOGY_TRIANGLELIST);
        l->DrawInstanced(3,1,0,0);
        Barrier(l,back,D3D12_RESOURCE_STATE_RENDER_TARGET,D3D12_RESOURCE_STATE_PRESENT);
        Barrier(l,prediction,D3D12_RESOURCE_STATE_PIXEL_SHADER_RESOURCE,D3D12_RESOURCE_STATE_COMMON);
        Check(l->Close(),"generated close");
        ID3D12CommandList* submitted[]={l};queue->ExecuteCommandLists(1,submitted);
        slot.busy=done; // caller signals this value immediately after submission
'''+s[pos:]
p.write_text(s)
p=Path('fg/source/main.cpp')
s=p.read_text().replace('            D3D12_DESCRIPTOR_HEAP_DESC sr{};', '            if(nativeWarp_)d.experimentalWarp.BindPrediction(d.device.Get(),d.v129Surface.Get());\n            D3D12_DESCRIPTOR_HEAP_DESC sr{};',1)
s=s.replace('if(v130WarpEnabled_)v130SpecAlpha=alpha;', 'if(nativeWarp_ || v130WarpEnabled_)v130SpecAlpha=alpha;')
old='if(!reuseWarp && !v130WarpEnabled_){ID3D12CommandList* lists[]={d.v129CopyLists[frame].Get()};d.queue->ExecuteCommandLists(1,lists);}'
assert s.count(old)==1
s=s.replace(old,'''if(!reuseWarp && !v130WarpEnabled_) {
                        bool corrected=false;
                        if(nativeWarp_ && previousTime>0 && latestTime>previousTime && latestTime-previousTime<=freq/10) {
                            const auto age=LONGLONG(gV131PoseAgeMs*double(freq)/1000.0);
                            const auto anchor=std::max<LONGLONG>(1,latestTime-age);
                            const auto prior=v130CameraBetween(std::max<LONGLONG>(1,previousTime-age),anchor);
                            const auto current=v130CameraSince(anchor);
                            const auto dx=std::clamp(current.first-v130SpecAlpha*prior.first,-.12f,.12f);
                            const auto dy=std::clamp(current.second-v130SpecAlpha*prior.second,-.12f,.12f);
                            if(std::abs(dx)+std::abs(dy)>1e-6f) {
                                d.experimentalWarp.DrawPrediction(d.queue.Get(),frame,d.nextAllocatorFenceValue,d.v129Surface.Get(),
                                    d.backBuffers[frame].Get(),d.cachedBackbufferRtvs[frame],dx,dy,v130TanX,v130TanY);
                                corrected=true;
                            }
                        }
                        if(!corrected) {
                            ID3D12CommandList* lists[]={d.v129CopyLists[frame].Get()};
                            d.queue->ExecuteCommandLists(1,lists);
                        }
                    }''')
p.write_text(s)
p=Path('fg/REFLEX2-EXPERIMENTAL.txt')
s=p.read_text().replace('The original extrapolator produces generated images unchanged.', 'With Frame Warp enabled, generated images get a final mouse-based rotation correction. Fixed multipliers and Dynamic use the same path.')
p.write_text(s)

p=Path('fg/REFLEX2-EXPERIMENTAL.txt')
p.write_text(p.read_text().replace('Generated frames are not warped and may differ from warped real frames.',
    'Generated frames use estimated camera motion and a separate shader.'))
# Compile the exact embedded runtime shader on the Windows CI worker.
p=Path('fg/tests/extract_shaders.py')
with p.open('a') as stream:
    stream.write("""
s=(root/'source/ultra_native_framewarp.h').read_text()
(out/'generated_camera.hlsl').write_text(s.split('R"SHADER(',1)[1].split(')SHADER"',1)[0])
""")
p=Path('fg/tests/compile_shaders.cpp')
s=p.read_text()
s=s.replace('int main() {','''int main() {
    for(const char* entry : {"VS","PS","PSGenerated"}) {
        Microsoft::WRL::ComPtr<ID3DBlob> code,errors;
        HRESULT hr=D3DCompileFromFile(L"shader-check/generated_camera.hlsl",nullptr,nullptr,
            entry,entry[0]=='V'?"vs_5_0":"ps_5_0",D3DCOMPILE_OPTIMIZATION_LEVEL3,0,&code,&errors);
        if(errors)std::fwrite(errors->GetBufferPointer(),1,errors->GetBufferSize(),stderr);
        if(FAILED(hr))return 1;
        std::printf("Compiled final camera shader %s\\n",entry);
    }''')
p.write_text(s)
