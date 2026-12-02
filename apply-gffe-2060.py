from pathlib import Path
import sys
sys.stderr=sys.stdout
root=Path('fg')
p=root/'source/v117_extrapolation.h'
s=p.read_text(encoding='utf-8')
def sub(a,b):
    global s
    assert s.count(a)==1,(a,s.count(a))
    s=s.replace(a,b)
sub('ComPtr<ID3D12PipelineState> pso_;','ComPtr<ID3D12PipelineState> pso_,cachePSO_;\n    ComPtr<ID3D12Resource> background_[2];\n    ComPtr<ID3D12DescriptorHeap> cacheRtv_;\n    UINT cacheW_{},cacheH_{},cacheRtvStride_{};')
sub('range.NumDescriptors=4;','range.NumDescriptors=5;')
sub('        if(!compact ||','''        cacheW_=(w+1)/2;cacheH_=(h+1)/2;
        auto bg=td;bg.Width=cacheW_;bg.Height=cacheH_;bg.Format=DXGI_FORMAT_R8G8B8A8_UNORM;
        bg.Flags=D3D12_RESOURCE_FLAG_ALLOW_RENDER_TARGET;
        for(auto& c:background_) HR(dev->CreateCommittedResource(&hp,D3D12_HEAP_FLAG_NONE,&bg,
            kFlowRead,nullptr,IID_PPV_ARGS(&c)),"GFFE background history");
        D3D12_DESCRIPTOR_HEAP_DESC br{};br.Type=D3D12_DESCRIPTOR_HEAP_TYPE_RTV;br.NumDescriptors=2;
        HR(dev->CreateDescriptorHeap(&br,IID_PPV_ARGS(&cacheRtv_)),"GFFE background RTV heap");
        cacheRtvStride_=dev->GetDescriptorHandleIncrementSize(br.Type);
        for(UINT c=0;c<2;++c){auto hnd=cacheRtv_->GetCPUDescriptorHandleForHeapStart();hnd.ptr+=c*cacheRtvStride_;
            dev->CreateRenderTargetView(background_[c].Get(),nullptr,hnd);}
        if(!compact ||''')
sub('hd.NumDescriptors=2*DlssExperiment::kMaxInputSets*4;','hd.NumDescriptors=4*DlssExperiment::kMaxInputSets*5;')
sub('for(UINT c=0;c<2;++c) for(UINT s=0;s<DlssExperiment::kMaxInputSets;++s) {','for(UINT pass=0;pass<2;++pass) for(UINT c=0;c<2;++c) for(UINT s=0;s<DlssExperiment::kMaxInputSets;++s) {')
sub('(c*DlssExperiment::kMaxInputSets+s)*4*stride_','((pass*2+c)*DlssExperiment::kMaxInputSets+s)*5*stride_')
sub('dev->CreateShaderResourceView(flowHistory_[1-c].Get(),&sd,hnd);','''dev->CreateShaderResourceView(flowHistory_[1-c].Get(),&sd,hnd);
            hnd.ptr+=stride_;sd.Format=DXGI_FORMAT_R8G8B8A8_UNORM;
            dev->CreateShaderResourceView(background_[pass?1-c:c].Get(),&sd,hnd);''')
sub('Texture2D<float2> priorFlow:register(t3);','Texture2D<float2> priorFlow:register(t3);\nTexture2D<float4> background:register(t4);')
sub('float fastMode;};','float cachePriorValid;};')
sub('horizon>0.00001 && fastMode<0.5','horizon>0.00001')
sub('if(fastMode<.5)q+=boundedChange(update,v,.018);','q+=boundedChange(update,v,.018);')
sub('if(fastMode<.5 && confidence>.80','if(confidence>.80')
sub('if(fastMode<.5 && priorScale>0.0','if(priorScale>0.0')
sub('float4 PS(V i):SV_Target {','''// RGB-only GFFE-inspired cache in current real-frame coordinates.
// Point sampling keeps invalid/foreground pixels from bleeding into valid history.
float4 cacheAt(float2 uv){
    uint w,h;background.GetDimensions(w,h);
    return background.Load(int3(min(uint2(saturate(uv)*float2(w,h)),uint2(w-1,h-1)),0));
}
float2 cameraFlow(V i,float2 uv){
    return i.globalMotion+i.gradX*(uv.x-.5)+i.gradY*(uv.y-.5);
}
float4 CachePS(V i):SV_Target{
    float2 uv=i.uv;
    if(i.scene>.25 || uv.y<=top || uv.y>=1-bottom || length((uv-.5)*float2(aspect,1))<=centerRadius)
        return float4(0,0,0,0);
    float2 v=flow(uv),cam=cameraFlow(i,uv),q=uv+v,bgq=uv+cam;
    float3 rgb=currentFrame.SampleLevel(samp,uv,0).rgb;
    if(inside(q)&&length(v-cam)<.004&&length(v)<maxMotion){
        float residual=colorError(rgb,previousFrame.SampleLevel(samp,q,0).rgb);
        if(residual<.045){
            float certainty=.68;
            if(cachePriorValid>.5 && inside(bgq)){
                float4 old=cacheAt(bgq);
                if(old.a>.5 && colorError(old.rgb,rgb)<.06)certainty=min(1.0,old.a+.18);
            }
            return float4(rgb,certainty);
        }
    }
    // Keep confident background behind a differently moving foreground for a bounded time.
    if(cachePriorValid>.5 && inside(bgq) && length(v-cam)>.006){
        float4 old=cacheAt(bgq);
        if(old.a>.6)return float4(old.rgb,max(0.0,old.a-.085));
    }
    return float4(0,0,0,0);
}
float2 trajectory(float2 v,float2 q,float dt){
    if(priorScale<=0.0 || !inside(q+v))return v;
    float2 older=oldFlow(q+v);
    float2 diff=v-older;
    if(length(diff)>.008 || dot(v,older)<0)return v;
    // Current backward displacement and previous backward displacement normalized to current dt.
    // Difference predicts bounded acceleration, not a second frame-generation method.
    return v+boundedChange(diff,v,.004)*(.5*(1+dt));
}
float4 PS(V i):SV_Target {''')
sub('float2 v=flow(uv),q=uv+horizon*v;','float2 v=flow(uv),q=uv+horizon*trajectory(v,uv,horizon);')
sub('float2 update=horizon*(mv-v);','float2 update=uv+horizon*trajectory(mv,q,horizon)-q;')
sub('float cycle=length((q-horizon*mv)-uv);','float cycle=length((q-horizon*trajectory(mv,q,horizon))-uv);')
sub('    // Historical recovery:','''    // Recover persistent, previously verified background only for plausible disocclusions.
    [branch] if(confidence<.42 && i.scene<.25){
        float2 cam=cameraFlow(i,uv),bgq=uv+horizon*cam;
        if(inside(bgq)&&length(cam)<maxMotion&&length(v-cam)>.006){
            float4 cached=cacheAt(bgq);
            if(cached.a>.74 && colorError(cached.rgb,currentFrame.SampleLevel(samp,bgq,0).rgb)>.065)
                return float4(cached.rgb,1);
        }
    }
    // Historical recovery:''')
sub('HR(dev->CreateGraphicsPipelineState(&p,IID_PPV_ARGS(&pso_)),"V117 extrapolation PSO");','''HR(dev->CreateGraphicsPipelineState(&p,IID_PPV_ARGS(&pso_)),"V117 extrapolation PSO");
        ComPtr<ID3DBlob> cachePs;compile("CachePS","ps_5_0",cachePs);
        p.PS={cachePs->GetBufferPointer(),cachePs->GetBufferSize()};p.RTVFormats[0]=DXGI_FORMAT_R8G8B8A8_UNORM;
        HR(dev->CreateGraphicsPipelineState(&p,IID_PPV_ARGS(&cachePSO_)),"GFFE cache PSO");''')
sub('    void Draw(ID3D12GraphicsCommandList* list,','''    // Recorded only once per admitted real pair, on the existing speculative queue.
    // No generated image is ever written back to the cache.
    void UpdateBackground(ID3D12GraphicsCommandList* list,UINT color,UINT set,float priorScale,bool valid) {
        auto* dst=background_[color].Get();
        Transition(list,dst,kFlowRead,D3D12_RESOURCE_STATE_RENDER_TARGET);
        list->SetPipelineState(cachePSO_.Get());list->SetGraphicsRootSignature(pureRoot_.Get());
        ID3D12DescriptorHeap* heaps[]={heap_.Get()};list->SetDescriptorHeaps(1,heaps);
        auto handle=heap_->GetGPUDescriptorHandleForHeapStart();
        handle.ptr+=((2+color)*DlssExperiment::kMaxInputSets+set)*5*stride_;
        list->SetGraphicsRootDescriptorTable(0,handle);
        float args[12]={1.f,1.f/w_,1.f/h_,.12f,.055f,.12f,.005f,float(w_)/h_,priorScale,float(flowW_),float(flowH_),valid?1.f:0.f};
        list->SetGraphicsRoot32BitConstants(1,12,args,0);
        D3D12_VIEWPORT vp{0,0,float(cacheW_),float(cacheH_),0,1};D3D12_RECT sc{0,0,LONG(cacheW_),LONG(cacheH_)};
        auto rtv=cacheRtv_->GetCPUDescriptorHandleForHeapStart();rtv.ptr+=color*cacheRtvStride_;
        list->RSSetViewports(1,&vp);list->RSSetScissorRects(1,&sc);list->OMSetRenderTargets(1,&rtv,FALSE,nullptr);
        list->IASetPrimitiveTopology(D3D_PRIMITIVE_TOPOLOGY_TRIANGLELIST);list->DrawInstanced(3,1,0,0);
        Transition(list,dst,D3D12_RESOURCE_STATE_RENDER_TARGET,kFlowRead);
    }
    void Draw(ID3D12GraphicsCommandList* list,''')
sub('(color*DlssExperiment::kMaxInputSets+set)*4*stride_','(color*DlssExperiment::kMaxInputSets+set)*5*stride_')
sub('fastMode?1.0f:0.0f','0.0f')
p.write_bytes(s.encode('utf-8'))
p=root/'source/main.cpp'
s=p.read_text(encoding='utf-8')
sub('LONGLONG latestTime=0,previousTime=0,lastSubmit=0,nextSynthetic=0,previousFlowDelta=0;','LONGLONG latestTime=0,previousTime=0,lastSubmit=0,nextSynthetic=0,previousFlowDelta=0;\n            LONGLONG cacheTime=0;UINT cacheColor=0;')
sub('specSequence=0;haveReal=false;latestTime=previousTime=lastSubmit=nextSynthetic=previousFlowDelta=0;','specSequence=0;cacheTime=0;haveReal=false;latestTime=previousTime=lastSubmit=nextSynthetic=previousFlowDelta=0;')
sub('                    d.extrapolator.Draw(d.v129SpecList.Get(),','''                    const bool updateCache=cacheTime!=latestTime || cacheColor!=color;
                    if(updateCache)d.extrapolator.UpdateBackground(d.v129SpecList.Get(),color,motionSet,priorScale,
                        priorScale>0.f && cacheTime!=0 && cacheTime==previousTime && cacheColor==1-color);
                    d.extrapolator.Draw(d.v129SpecList.Get(),''')
sub('priorScale,gpuCost>displayStep/3);','priorScale,false);')
sub('                        specSequence=lastSequence;specOrdinal=synthetic;specStart=finalNow.QuadPart;','''                        if(updateCache){cacheTime=latestTime;cacheColor=color;}
                        specSequence=lastSequence;specOrdinal=synthetic;specStart=finalNow.QuadPart;''')
p.write_bytes(s.encode('utf-8'))
p=root/'tests/compile_shaders.cpp'
s=p.read_text(encoding='utf-8')
sub('for(const char* entry : {"VS","PS"})','for(const char* entry : {"VS","PS","CachePS"})')
p.write_bytes(s.encode('utf-8'))
(root/'START-HERE.txt').write_text('FG RTX 2060 ExtraSS + GFFE experimental. NvFBC CUDA, NvOFA 4x4 FAST, Reflex + Boost. Screen-space trajectory and persistent half-resolution background cache; no alternate capture or extrapolation algorithm. Uncertain pixels may retain real color. No official neural model or live GPU validation. Extract all files and launch FG.exe.\n',encoding='utf-8')
print('GFFE patch applied: persistent ping-pong background, bounded trajectories, strict full shader path.')
