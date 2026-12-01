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

# Build a temporal foreground mask from pristine captures and composite the latest
# foreground at the final output stage on both real and generated frames.
def once(s, a, b):
    if s.count(a)!=1: raise RuntimeError("Foreground patch anchor: "+a)
    return s.replace(a,b)

p=root/'source/v130_protected_warp.h'
s=p.read_text()
i=s.index('float4 PSMask(')
j=s.index('float maskAt(',i)
s=s[:i]+'''// Cost of matching a small image patch under a candidate displacement.
float patchError(float2 u,float2 shift) {
    float total=0;
    const float2 taps[5]={float2(0,0),float2(2,0),float2(-2,0),float2(0,2),float2(0,-2)};
    [unroll]for(int k=0;k<5;++k) {
        float2 a=u+taps[k]*pixel;
        total+=diff(realNow.SampleLevel(bilinear,a,0).rgb,realOld.SampleLevel(bilinear,a+shift,0).rgb);
    }
    return total*.2;
}
float4 PSMask(V v):SV_Target {
    float2 u=v.uv,q=project(u,history);
    if(historyValid<.5 || !inside(q))return 0;
    float travel=length((q-u)/pixel);
    if(travel<.65)return 0;
    float world=patchError(u,q-u);
    if(world<.018)return 0;
    float best=patchError(u,float2(0,0));
    float2 offset=0;
    // Search independent motion only where the camera model leaves a residual.
    if(best>.024) {
        const float2 axes[4]={float2(1,0),float2(-1,0),float2(0,1),float2(0,-1)};
        [unroll]for(int level=0;level<2;++level) {
            float2 origin=offset;
            [unroll]for(int k=0;k<4;++k) {
                float2 candidate=origin+axes[k]*pixel*(level==0?4:1);
                if(inside(u+candidate)) {
                    float cost=patchError(u,candidate);
                    if(cost<best){best=cost;offset=candidate;}
                }
            }
        }
    }
    float separation=length((q-u-offset)/pixel);
    float evidence=smoothstep(.014,.075,world-best)*(1-smoothstep(.025,.105,best));
    float prev=protectOld.SampleLevel(bilinear,u+offset,0).r;
    float weight=evidence*smoothstep(.65,2.5,separation)*lerp(.75,1,prev);
    return float4(weight,0,0,1);
}
'''+s[j:]
s=once(s,'    ID3D12Resource* NativeMask()', '''    UINT ForegroundIndex() const {return index_;}
    ID3D12Resource* Original(UINT i) const {return real_[i].Get();}
    ID3D12Resource* Mask(UINT i) const {return mask_[i].Get();}
    ID3D12Resource* NativeMask()''')
s=once(s,'Params p,ID3D12Resource* generatedSource){','Params p,ID3D12Resource* generatedSource,bool maskOnly=false){')
s=once(s,'        Barrier(l,back,D3D12_RESOURCE_STATE_PRESENT,D3D12_RESOURCE_STATE_RENDER_TARGET);draw(warp_', '        if(!maskOnly){Barrier(l,back,D3D12_RESOURCE_STATE_PRESENT,D3D12_RESOURCE_STATE_RENDER_TARGET);draw(warp_')
s=once(s,'target);Barrier(l,back,D3D12_RESOURCE_STATE_RENDER_TARGET,D3D12_RESOURCE_STATE_PRESENT);','target);Barrier(l,back,D3D12_RESOURCE_STATE_RENDER_TARGET,D3D12_RESOURCE_STATE_PRESENT);}')
p.write_text(s)
p=root/'source/main.cpp'
s=p.read_text()
s=once(s,'if(v130WarpEnabled_)d.v130Warp.Init(d.device.Get(),d.backBuffers[0].Get(),v132Native_);','if(nativeWarp_ || v130WarpEnabled_)d.v130Warp.Init(d.device.Get(),d.backBuffers[0].Get(),nativeWarp_ || v132Native_);')
s=once(s,'if(v130WarpEnabled_){d.v130Warp.ResetHistory();','if(nativeWarp_ || v130WarpEnabled_){d.v130Warp.ResetHistory();')
s=once(s,'if(v130WarpEnabled_ && !d.v130Warp.Available','if((nativeWarp_ || v130WarpEnabled_) && !d.v130Warp.Available')
s=once(s,'BindPrediction(d.device.Get(),d.v129Surface.Get());','BindPrediction(d.device.Get(),d.v129Surface.Get(),d.v130Warp);')
s=once(s,'if(std::abs(dx)+std::abs(dy)>1e-6f) {','{')
s=once(s,'dx,dy,v130TanX,v130TanY);','dx,dy,v130TanX,v130TanY,d.v130Warp.ForegroundIndex());')
i=s.index('const UINT64 warpDone=',s.index('const auto poseTime=',s.index('// NGX registration/late')))
s=s[:i]+'''V130ProtectedWarp::Params mask{};
                    if(v130Anchor>0 && poseTime>v130Anchor && poseTime-v130Anchor<freq/10) {
                        const auto motion=v130CameraBetween(v130Anchor,poseTime);
                        mask.historyX=motion.first;mask.historyY=motion.second;mask.historyValid=1;
                    }
                    v130Anchor=poseTime;
                    mask.tanX=v130TanX;mask.tanY=v130TanY;mask.invW=1.f/d.width;mask.invH=1.f/d.height;
                    mask.keyR=gCrosshairKeyRed;mask.keyG=gCrosshairKeyGreen;mask.keyB=gCrosshairKeyBlue;
                    mask.keyThreshold=gCrosshairColorThreshold;
                    d.v130Warp.Submit(d.queue.Get(),d.frameFence.Get(),d.nextAllocatorFenceValue++,d.backBuffers[frame].Get(),
                        d.cachedBackbufferRtvs[frame],true,true,mask,nullptr,true);
                    '''+s[i:]
s=once(s,'&SampleUltraNativeCamera,v130Aspect,','&SampleUltraNativeCamera,d.v130Warp.ForegroundIndex(),v130Aspect,')
s=once(s,'gDLSS.CompactFlowHeight(),priorScale,true);','gDLSS.CompactFlowHeight(),priorScale,true,nativeWarp_);')
p.write_text(s)
p=root/'source/v117_extrapolation.h'
s=p.read_text()
s=once(s,'float priorScale,bool fastMode=false)', 'float priorScale,bool fastMode=false,bool autoForeground=false)')
s=once(s,'0.12f,0.055f,0.12f,0.005f,','0.12f,autoForeground?-1.f:0.055f,autoForeground?-1.f:0.12f,autoForeground?0.f:0.005f,')
p.write_text(s)
p=root/'source/ultra_native_framewarp.h'
s=p.read_text()
s='#include "v130_protected_warp.h"\n'+s
s=once(s,'D3D12_GPU_DESCRIPTOR_HANDLE predictedSrv_{};', 'D3D12_GPU_DESCRIPTOR_HANDLE table_[2][2]{};')
s=once(s,'dh.NumDescriptors=2;dh.Flags','dh.NumDescriptors=12;dh.Flags')
s=once(s,'range.NumDescriptors=1','range.NumDescriptors=3')
i=s.index('void BindPrediction(')
j=s.index('    void DrawPrediction',i)
s=s[:i]+'''void BindPrediction(ID3D12Device* dev,ID3D12Resource* prediction,const V130ProtectedWarp& foreground) {
        auto cpu=sampleHeap_->GetCPUDescriptorHandleForHeapStart();
        auto gpu=sampleHeap_->GetGPUDescriptorHandleForHeapStart();
        const UINT stride=dev->GetDescriptorHandleIncrementSize(D3D12_DESCRIPTOR_HEAP_TYPE_CBV_SRV_UAV);
        for(UINT source=0;source<2;++source)for(UINT i=0;i<2;++i) {
            table_[source][i]=gpu;
            ID3D12Resource* resources[]={source?prediction:result_.Get(),foreground.Original(i),foreground.Mask(i)};
            for(auto* resource:resources) {
                dev->CreateShaderResourceView(resource,nullptr,cpu);cpu.ptr+=stride;gpu.ptr+=stride;
            }
        }
    }
'''+s[j:]
s=once(s,'float tanX,float tanY) {','float tanX,float tanY,UINT foreground) {')
s=once(s,'(0,predictedSrv_)','(0,table_[1][foreground])')
s=once(s,'(*sample)(LONGLONG),float aspect','(*sample)(LONGLONG),UINT foreground,float aspect')
s=once(s,'SetGraphicsRootDescriptorTable(0,sampleHeap_->GetGPUDescriptorHandleForHeapStart())','SetGraphicsRootDescriptorTable(0,table_[0][foreground])')
s=once(s,'float4 VS(uint id:', '''Texture2D<float4> Original:register(t1);
Texture2D<float> Mask:register(t2);
float4 composite(int2 p,float4 world){
    return lerp(world,Original.Load(int3(p,0)),smoothstep(.11,.72,Mask.Load(int3(p,0))));
}
float4 VS(uint id:''')
s=once(s,'return float4(Warped.Load(int3(int2(position.xy),0)).rgb,1.0);','return composite(int2(position.xy),float4(Warped.Load(int3(int2(position.xy),0)).rgb,1.0));')
s=once(s,'    if(uv.y<=.055 || uv.y>=.88 || dot(center,center)<=.005*.005)return base;', '')
i=s.index('    float2 qc=')
j=s.index('\n}',i)
s=s[:i]+'''    if(any(q<0)||any(q>1))return base;
    float weight=Mask.Load(int3(int2(pos.xy),0));
    // A stale mask at a moving weapon edge must release the prediction.
    float3 last=Original.Load(int3(int2(pos.xy),0)).rgb;
    float3 err=abs(last-base.rgb);
    weight*=1-smoothstep(.035,.15,max(err.r,max(err.g,err.b)));
    float2 mapped=lerp(q,uv,smoothstep(.10,.76,weight));
    return Warped.SampleLevel(linearClamp,mapped,0);'''+s[j:]
p.write_text(s)

p=root/'source/v117_extrapolation.h'
s=p.read_text().replace('|| dot(center,center)<=centerRadius*centerRadius','|| (centerRadius>0 && dot(center,center)<=centerRadius*centerRadius)')
p.write_text(s)
p=root/'REFLEX2-EXPERIMENTAL.txt'
with p.open('a') as f:
    f.write('\nAutomatic motion protection (Frame Warp enabled): patches are compared with camera-aligned and independently moving neighbors across the image. Generated frames retain their own predicted color. No HUD layout or weapon position is required. Confidence can drop during abrupt motion or occlusion.\n')

# Estimate how much of the observed local motion follows the camera on real frames.
p=root/'source/v130_protected_warp.h'
s=p.read_text()
s=once(s,'float weight=evidence*smoothstep(.65,2.5,separation)*lerp(.75,1,prev);','''float2 cameraPixels=(q-u)/pixel;
    float follow=saturate(dot(offset/pixel,cameraPixels)/max(dot(cameraPixels,cameraPixels),1e-4));
    float observed=(1-follow)*evidence*smoothstep(.65,2.5,separation);
    float weight=lerp(observed,prev,.38*evidence*(1-smoothstep(.02,.09,best)));''')
p.write_text(s)

# Choose a displacement supported by the current/previous color pair at flow boundaries.
p=root/'source/v117_extrapolation.h'
s=p.read_text()
mark='float4 PS(V i):SV_Target {'
s=once(s,mark,'''float motionError(float2 dest,float2 v) {
    float2 src=dest+horizon*v, old=src+v;
    if(any(src<0)||any(src>1)||any(old<0)||any(old>1)||dot(v,v)>maxMotion*maxMotion)return 100;
    float2 mismatch=(flow(src)-v)/motionInv;
    float3 delta=abs(currentFrame.SampleLevel(samp,src,0).rgb-previousFrame.SampleLevel(samp,old,0).rgb);
    return dot(delta,float3(.299,.587,.114))+.012*min(16,length(mismatch));
}
'''+mark)
s=once(s,'float2 v=flow(uv),q=uv+horizon*v;','''float2 v=flow(uv);
    if(top<0 && length((flow(uv+horizon*v)-v)/motionInv)>1.25) {
        float best=motionError(uv,v);
        float2 stepUV=1/max(gridExtent,1);
        const float2 axis[4]={float2(-1,0),float2(1,0),float2(0,-1),float2(0,1)};
        [unroll]for(int k=0;k<4;++k) {
            float2 alt=flow(uv+axis[k]*stepUV);
            float cost=motionError(uv,alt);
            if(cost+.012<best){v=alt;best=cost;}
        }
    }
    float2 q=uv+horizon*v;''')
p.write_text(s)

p=root/'source/ultra_native_framewarp.h'
s=p.read_text()
s=once(s,'dh.NumDescriptors=12','dh.NumDescriptors=20')
s=once(s,'range.NumDescriptors=3','range.NumDescriptors=5')
s=once(s,'foreground.Mask(i)}','foreground.Mask(i),foreground.Original(1-i),foreground.Mask(1-i)}')
s=once(s,'params[1].Constants={0,0,6}','params[1].Constants={0,0,8}')
s=once(s,'float tanY,UINT foreground)','float tanY,UINT foreground,float oldYaw,float oldPitch)')
s=once(s,'1.f/w_,1.f/h_};','1.f/w_,1.f/h_,oldYaw,oldPitch};')
s=once(s,'SetGraphicsRoot32BitConstants(1,6,args','SetGraphicsRoot32BitConstants(1,8,args')
s=once(s,'float2 invSize;};','float2 invSize;float2 toPrevious;};')
s=once(s,'float4 PSGenerated(float4 pos:SV_Position):SV_Target {','''Texture2D<float4> Previous:register(t3);
Texture2D<float> PreviousMask:register(t4);
float2 mapPrevious(float2 uv) {
    float3 r=float3((2*uv-1)*tanHalf,1);
    float sy,cy,sp,cp;sincos(toPrevious.x,sy,cy);sincos(toPrevious.y,sp,cp);
    r=float3(cy*r.x+sy*r.z,r.y,cy*r.z-sy*r.x);
    r=float3(r.x,cp*r.y+sp*r.z,cp*r.z-sp*r.y);
    return .5+.5*r.xy/(max(.05,r.z)*tanHalf);
}
float4 PSGenerated(float4 pos:SV_Position):SV_Target {''')
s=once(s,'return Warped.SampleLevel(linearClamp,mapped,0);','''float4 scene=Warped.SampleLevel(linearClamp,mapped,0);
    float edge=saturate(Mask.SampleLevel(linearClamp,mapped,0)-weight);
    if(edge>.12 && max(abs(toPrevious.x),abs(toPrevious.y))<.30) {
        float2 prev=mapPrevious(uv);
        if(all(prev>invSize*3) && all(prev<1-invSize*3)) {
            float clean=1-smoothstep(.05,.38,PreviousMask.SampleLevel(linearClamp,prev,0));
            // Verify the background on the visible side of the foreground boundary.
            float2 outward=(uv-mapped)/invSize;
            float2 probe=uv+invSize*3*outward/max(1,length(outward));
            float2 ref=mapPrevious(probe);
            if(all(probe>=0)&&all(probe<=1)&&all(ref>=0)&&all(ref<=1)){
                float3 a=Warped.SampleLevel(linearClamp,probe,0).rgb;
                float3 b=Previous.SampleLevel(linearClamp,ref,0).rgb;
                float agree=1-smoothstep(.025,.105,dot(abs(a-b),float3(.299,.587,.114)));
                clean*=1-smoothstep(.05,.38,PreviousMask.SampleLevel(linearClamp,ref,0));
                float4 recovered=Previous.SampleLevel(linearClamp,prev,0);
                scene=lerp(lerp(scene,base,.65*edge),recovered,agree*clean*edge);
            }
        }
    }
    return scene;''')
p.write_text(s)
p=root/'source/main.cpp'
s=p.read_text()
s=once(s,'float gV131PoseAgeMs=','bool gGeneratedMouseCorrection=true;\nfloat gV131PoseAgeMs=')
s=once(s,'    gDedicatedMouseThread=GetPrivateProfileIntW','    gGeneratedMouseCorrection=GetPrivateProfileIntW(L"Warp",L"generated_mouse_correction",1,mouseIni.c_str())!=0;\n    gDedicatedMouseThread=GetPrivateProfileIntW')
s=once(s,'if(nativeWarp_ && previousTime>0','if(nativeWarp_ && gGeneratedMouseCorrection && previousTime>0')
s=once(s,'dx,dy,v130TanX,v130TanY,d.v130Warp.ForegroundIndex());','dx,dy,v130TanX,v130TanY,d.v130Warp.ForegroundIndex(),current.first+prior.first,current.second+prior.second);')
p.write_text(s)
p=root/'FrameWarp.ini'
s=p.read_text()
if '[Warp]' in s:s=s.replace('[Warp]','[Warp]\ngenerated_mouse_correction=1',1)
else:s+='\\n[Warp]\\ngenerated_mouse_correction=1\\n'.replace('\\n','\n')
p.write_text(s)

# Avoid mixing two positions of a moving silhouette on the same generated frame.
p=root/'source/v117_extrapolation.h'
s=p.read_text()
s=once(s,'    return lerp(base,next,saturate(confidence));','''    float3 separation=abs(next.rgb-base.rgb);
    float travel=length(horizon*v/motionInv);
    if(travel>.75 && max(separation.r,max(separation.g,separation.b))>.045) {
        // Verify motion correspondence beside the sample as well as at its center.
        // A single matching texel can otherwise admit a piece of old foreground.
        float2 across=normalize(float2(-v.y/motionInv.y,v.x/motionInv.x))*motionInv*1.5;
        float3 e1=abs(currentFrame.SampleLevel(samp,q+across,0).rgb-
                      previousFrame.SampleLevel(samp,old+across,0).rgb);
        float3 e2=abs(currentFrame.SampleLevel(samp,q-across,0).rgb-
                      previousFrame.SampleLevel(samp,old-across,0).rgb);
        float patch=.5*dot(e1+e2,float3(.299,.587,.114));
        return confidence>=.60 && patch<.105 ? next : base;
    }
    return lerp(base,next,saturate(confidence));''')
p.write_text(s)
p=root/'source/ultra_native_framewarp.h'
s=p.read_text()
s=once(s,'scene=lerp(lerp(scene,base,.65*edge),recovered,agree*clean*edge);','''// A marginal history sample must not leave a translucent outline.
                // Verify a second point farther into the visible background.
                float2 probe2=probe+(probe-uv);
                float2 ref2=mapPrevious(probe2);
                if(edge>.50 && agree*clean>.80 && all(probe2>=0) && all(probe2<=1) &&
                   all(ref2>=0) && all(ref2<=1)) {
                    float3 gap=abs(Warped.SampleLevel(linearClamp,probe2,0).rgb-
                                   Previous.SampleLevel(linearClamp,ref2,0).rgb);
                    if(max(gap.r,max(gap.g,gap.b))<.075 &&
                       PreviousMask.SampleLevel(linearClamp,ref2,0)<.10)scene=recovered;
                }''')
p.write_text(s)
