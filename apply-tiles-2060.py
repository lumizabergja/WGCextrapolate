from pathlib import Path
import sys
sys.stderr = sys.stdout
root = Path('fg')
p = root/'source/v117_extrapolation.h'
s = p.read_text(encoding='utf-8')
def sub(a,b):
    global s
    assert s.count(a)==1,(a,s.count(a))
    s=s.replace(a,b)

# A dedicated R8 risk texture per real-frame history index, with immutable SRVs.
# The tile update shares the existing once-per-admitted-real-pair command list.
sub('pso_,cachePSO_;','pso_,cachePSO_,tilePSO_;')
sub('ComPtr<ID3D12Resource> background_[2];','ComPtr<ID3D12Resource> background_[2],tileRisk_[2];')
sub('UINT cacheW_{},cacheH_{},cacheRtvStride_{};','UINT cacheW_{},cacheH_{},cacheRtvStride_{},tileW_{},tileH_{};')
sub('range.NumDescriptors=5;','range.NumDescriptors=6;')
sub('        D3D12_DESCRIPTOR_HEAP_DESC br{};br.Type=D3D12_DESCRIPTOR_HEAP_TYPE_RTV;br.NumDescriptors=2;', '''        tileW_=(w+15)/16;tileH_=(h+15)/16;
        auto tr=bg;tr.Width=tileW_;tr.Height=tileH_;tr.Format=DXGI_FORMAT_R8_UNORM;
        for(auto& t:tileRisk_) HR(dev->CreateCommittedResource(&hp,D3D12_HEAP_FLAG_NONE,&tr,
            kFlowRead,nullptr,IID_PPV_ARGS(&t)),"Tile risk texture");
        D3D12_DESCRIPTOR_HEAP_DESC br{};br.Type=D3D12_DESCRIPTOR_HEAP_TYPE_RTV;br.NumDescriptors=4;''')
sub('dev->CreateRenderTargetView(background_[c].Get(),nullptr,hnd);}', '''dev->CreateRenderTargetView(background_[c].Get(),nullptr,hnd);
            hnd.ptr+=2*cacheRtvStride_;
            dev->CreateRenderTargetView(tileRisk_[c].Get(),nullptr,hnd);}''')
sub('hd.NumDescriptors=4*DlssExperiment::kMaxInputSets*5;','hd.NumDescriptors=4*DlssExperiment::kMaxInputSets*6;')
sub('((pass*2+c)*DlssExperiment::kMaxInputSets+s)*5*stride_','((pass*2+c)*DlssExperiment::kMaxInputSets+s)*6*stride_')
sub('dev->CreateShaderResourceView(background_[pass?1-c:c].Get(),&sd,hnd);','''dev->CreateShaderResourceView(background_[pass?1-c:c].Get(),&sd,hnd);
            hnd.ptr+=stride_;sd.Format=DXGI_FORMAT_R8_UNORM;
            dev->CreateShaderResourceView(tileRisk_[pass?1-c:c].Get(),&sd,hnd);''')
sub('Texture2D<float4> background:register(t4);','Texture2D<float4> background:register(t4);\nTexture2D<float> tileRisk:register(t5);')
sub('float4 PS(V i):SV_Target {','''// One tile-risk pixel per 16x16 real-image pixels, calculated once per admitted pair.
// Classify photometric failure and motion boundaries using five sparse probes.
float tileProbe(float2 q,float2 refMotion){
    q=clamp(q,.5*motionInv,1-.5*motionInv);
    float2 v=flow(q),old=q+v;
    float boundary=smoothstep(.002,.009,length(v-refMotion));
    if(!inside(old)||length(v)>maxMotion)return 1.0;
    float residual=colorError(currentFrame.SampleLevel(samp,q,0).rgb,previousFrame.SampleLevel(samp,old,0).rgb);
    return max(boundary,smoothstep(.045,.14,residual));
}
float TilePS(V i):SV_Target{
    float2 uv=clamp((floor(i.p.xy)*16.0+8.0)*motionInv,.5*motionInv,1-.5*motionInv);
    if(i.scene>.25)return 0;
    float2 v=flow(uv),d=6.0*motionInv;
    float risk=tileProbe(uv,v);
    risk=max(risk,tileProbe(uv+float2(d.x,d.y),v));
    risk=max(risk,tileProbe(uv+float2(-d.x,d.y),v));
    risk=max(risk,tileProbe(uv+float2(d.x,-d.y),v));
    risk=max(risk,tileProbe(uv-d,v));
    return risk;
}
float riskAt(float2 uv){
    uint w,h;tileRisk.GetDimensions(w,h);
    uint2 t=min(uint2(saturate(uv)/motionInv)/16u,uint2(w-1,h-1));
    return tileRisk.Load(int3(t,0));
}
// Evaluate a motion hypothesis against its own current and previous real-frame
// correspondence. A candidate cannot be accepted just because a neighbor looks clean.
void considerTile(float2 uv,float2 seed,inout float best,inout float second,inout float4 chosen,inout float4 runner){
    if(length(seed)>maxMotion)return;
    float2 q=uv+horizon*trajectory(seed,uv,horizon);
    if(!inside(q))return;
    float2 mv=flow(q),old=q+mv;
    if(!inside(old)||length(mv)>maxMotion)return;
    float cycle=length(q-horizon*trajectory(mv,q,horizon)-uv);
    float agreement=length(mv-seed);
    if(cycle>.004 || agreement>.009)return;
    float4 candidate=currentFrame.SampleLevel(samp,q,0);
    float residual=colorError(candidate.rgb,previousFrame.SampleLevel(samp,old,0).rgb);
    if(residual>.08)return;
    float score=(1-smoothstep(.025,.08,residual))*
                (1-smoothstep(.0008,.004,cycle))*
                (1-smoothstep(.002,.009,agreement));
    if(score>best){second=best;runner=chosen;best=score;chosen=candidate;}
    else if(score>second){second=score;runner=candidate;}
}
float4 PS(V i):SV_Target {''')
sub('    return selectColor(base,next,saturate(confidence));','''    // Selective repair after the standard GFFE historical and persistent-cache recovery.
    // Coherent tiles never run the extra motion hypotheses. No extra neural model.
    [branch] if(confidence<.58 && i.scene<.25 && riskAt(uv)>.30){
        float2 d=4.0*motionInv;
        float best=0,second=0;float4 chosen=next,runner=next;
        considerTile(uv,flow(clamp(uv+float2(d.x,0),0,1)),best,second,chosen,runner);
        considerTile(uv,flow(clamp(uv-float2(d.x,0),0,1)),best,second,chosen,runner);
        considerTile(uv,flow(clamp(uv+float2(0,d.y),0,1)),best,second,chosen,runner);
        considerTile(uv,flow(clamp(uv-float2(0,d.y),0,1)),best,second,chosen,runner);
        considerTile(uv,cameraFlow(i,uv),best,second,chosen,runner);
        // Refuse ambiguous competing surfaces; never cross-fade them into double edges.
        if(best>max(.72,confidence+.18) && (best-second>.08 || colorError(chosen.rgb,runner.rgb)<.045))
            return float4(chosen.rgb,1);
    }
    return selectColor(base,next,saturate(confidence));''')
sub('HR(dev->CreateGraphicsPipelineState(&p,IID_PPV_ARGS(&cachePSO_)),"GFFE cache PSO");','''HR(dev->CreateGraphicsPipelineState(&p,IID_PPV_ARGS(&cachePSO_)),"GFFE cache PSO");
        ComPtr<ID3DBlob> tilePs;compile("TilePS","ps_5_0",tilePs);
        p.PS={tilePs->GetBufferPointer(),tilePs->GetBufferSize()};p.RTVFormats[0]=DXGI_FORMAT_R8_UNORM;
        HR(dev->CreateGraphicsPipelineState(&p,IID_PPV_ARGS(&tilePSO_)),"Tile risk PSO");''')
sub('((2+color)*DlssExperiment::kMaxInputSets+set)*5*stride_','((2+color)*DlssExperiment::kMaxInputSets+set)*6*stride_')
sub('(color*DlssExperiment::kMaxInputSets+set)*5*stride_','(color*DlssExperiment::kMaxInputSets+set)*6*stride_')
sub('        Transition(list,dst,D3D12_RESOURCE_STATE_RENDER_TARGET,kFlowRead);','''        Transition(list,dst,D3D12_RESOURCE_STATE_RENDER_TARGET,kFlowRead);
        // The update descriptor table references the opposite history index for t4/t5;
        // the classifier reads only real colors and motion (t0-t2), not its output.
        auto* tile=tileRisk_[color].Get();
        Transition(list,tile,kFlowRead,D3D12_RESOURCE_STATE_RENDER_TARGET);
        list->SetPipelineState(tilePSO_.Get());
        D3D12_VIEWPORT tv{0,0,float(tileW_),float(tileH_),0,1};D3D12_RECT ts{0,0,LONG(tileW_),LONG(tileH_)};
        auto trtv=cacheRtv_->GetCPUDescriptorHandleForHeapStart();trtv.ptr+=(2+color)*cacheRtvStride_;
        list->RSSetViewports(1,&tv);list->RSSetScissorRects(1,&ts);
        list->OMSetRenderTargets(1,&trtv,FALSE,nullptr);
        list->DrawInstanced(3,1,0,0);
        Transition(list,tile,D3D12_RESOURCE_STATE_RENDER_TARGET,kFlowRead);''')
assert 'float fastMode;' not in s
assert 'fastMode<.5' not in s
p.write_bytes(s.encode('utf-8'))
p=root/'tests/compile_shaders.cpp'
s=p.read_text(encoding='utf-8')
sub('for(const char* entry : {"VS","PS","CachePS"})','for(const char* entry : {"VS","PS","CachePS","TilePS"})')
p.write_bytes(s.encode('utf-8'))
(root/'START-HERE.txt').write_text('FG RTX 2060 ExtraSS + GFFE + Tiles (experimental, offline testing only). NvFBC CUDA / NvOFA 4x4 FAST / Reflex + Boost. 16x16 real-frame risk classification and selective motion repair; no alternate capture or synthesis algorithm, no adaptive fast-mode bypass. Uncertain pixels may still retain real color. No trained neural model, no physical RTX 2060 validation or anti-cheat compatibility claim. Extract all files and start FG.exe.\n',encoding='utf-8')
print('Tiles patch applied: 16x16 GPU risk map, confidence-gated candidate repair, explicit ambiguous-surface rejection.')
