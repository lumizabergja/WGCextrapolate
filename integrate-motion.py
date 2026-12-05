from pathlib import Path
root=Path('fg/source')
def between(s,a,b,replacement=''):
    start=s.index(a);end=s.index(b,start)
    return s[:start]+replacement+s[end:]
p=root/'v117_extrapolation.h'
s=p.read_text()
s=between(s,'        if(!compact','        D3D12_FEATURE')
s=s.replace('ID3D12Resource* compact,UINT flowW,UINT flowH','UINT flowW,UINT flowH')
s=s.replace('hd.NumDescriptors=NvofBridge::kFlowSlots*2*2','hd.NumDescriptors=6').replace('cr[0].NumDescriptors=1','cr[0].NumDescriptors=2').replace('cr[1].OffsetInDescriptorsFromTableStart=1','cr[1].OffsetInDescriptorsFromTableStart=2')
s=between(s,'ByteAddressBuffer packedFlow',')CONVERT',Path('Motion8.hlsl').read_text())
s=s.replace('"Convert","cs_5_0"','"Estimate","cs_5_0"')
s=between(s,'// UltraLite: dedicated fixed-cost path.',')HLSL";',Path('Prediction.hlsl').read_text())
s=between(s,'    void SaveMotion','        D3D12_UNORDERED_ACCESS_VIEW_DESC', '''    void EstimateMotion(ID3D12Device* dev,ID3D12GraphicsCommandList* list,UINT index) {
        auto* dst=flowHistory_[index].Get();
        const UINT offset=index*3;
        auto cpu=convertHeap_->GetCPUDescriptorHandleForHeapStart();cpu.ptr+=SIZE_T(offset)*stride_;
        D3D12_SHADER_RESOURCE_VIEW_DESC view{};
        view.ViewDimension=D3D12_SRV_DIMENSION_TEXTURE2D;view.Texture2D.MipLevels=1;
        view.Shader4ComponentMapping=D3D12_DEFAULT_SHADER_4_COMPONENT_MAPPING;
        view.Format=DXGI_FORMAT_B8G8R8A8_UNORM;
        dev->CreateShaderResourceView(color_[index].Get(),&view,cpu);cpu.ptr+=stride_;
        dev->CreateShaderResourceView(color_[1-index].Get(),&view,cpu);cpu.ptr+=stride_;
''')
s=s.replace('extent[]={flowW_,flowH_}','extent[]={w_,h_}').replace('list->Dispatch((flowW_+15)/16,(flowH_+7)/8,1)','list->Dispatch(flowW_,flowH_,1)')
p.write_text(s)
p=root/'dlss_bridge.cpp'
s=p.read_text().replace('    auto sourceDesc=source0->GetDesc();','    if (multiplier!=1) return; // D3D12 shader owns extrapolation motion.\n    auto sourceDesc=source0->GetDesc();',1)
p.write_text(s)
p=root/'main.cpp'
s=p.read_text()
s=between(s,'        if(gV102DirectOfa && !frameWarpEnabled_ && multiplier_!=1)', '        gDLSS.SetSharedDx12Ofa')
s=s.replace('if(gDLSS.MotionAnalysisWidth()!=width || gDLSS.MotionAnalysisHeight()!=height)','if(!d.v117Extrapolate && (gDLSS.MotionAnalysisWidth()!=width || gDLSS.MotionAnalysisHeight()!=height))')
s=s.replace('gDLSS.HardwareMotionAvailable() &&\n            srcDesc','(d.v117Extrapolate || gDLSS.HardwareMotionAvailable()) &&\n            srcDesc')
s=s.replace('if(!gSharedDx12Ofa) if((gDedicatedHistory','if(!d.v117Extrapolate && !gSharedDx12Ofa) if((gDedicatedHistory')
s=s.replace('if(!d.independentCudaHistory || !c.dedicatedHistory || gSharedDx12Ofa ||','if(gSharedDx12Ofa ||')
s=s.replace('native CUDA RAW + independent NvOFA history + DXGI waitable swapchain','native CUDA capture and a waitable DXGI swapchain')
s=s.replace('gDLSS.CompactFlowResource(0),gDLSS.CompactFlowWidth(),gDLSS.CompactFlowHeight()','(d.sourceWidth+7)/8,(d.sourceHeight+7)/8')
s=s.replace('gDLSS.CompactFlowWidth(),gDLSS.CompactFlowHeight()', '(d.sourceWidth+7)/8,(d.sourceHeight+7)/8')
s=s.replace('v121CompactLists[NvofBridge::kFlowSlots][2]','shaderMotionLists[2]').replace('for(UINT flow=0;flow<NvofBridge::kFlowSlots;++flow)for(UINT col=0;col<2;++col)', 'for(UINT col=0;col<2;++col)').replace('d.v121CompactLists[flow][col]','d.shaderMotionLists[col]').replace('SaveMotion(d.device.Get(),l.Get(),col,flow,gDLSS.CompactFlowResource(flow))','EstimateMotion(d.device.Get(),l.Get(),col)')
s=between(s,'            int stagedSlot=-1;', '            auto predictionTarget=')
s=between(s,'            auto retireFlow=', '            auto newRealReady=')
s=s.replace('bool haveReal=false,flowPending=false,flowResolved=false','bool haveReal=false,flowResolved=false')
s=between(s,'                collectMotion();\n                if(paused_', '                        specSequence=0;', '''                if(paused_ || !TargetForeground() || !foregroundActive_.load(std::memory_order_acquire) || IsIconic(target)) {
                    if(haveReal) {
                        flowResolved=false;
''')
s=between(s,'                // V128: claim only','                // V129: launch', '''                pollSpec(now.QuadPart);
                const bool realReady=newRealReady();
                if(!realReady)pollGpuCost();
''')
s=s.replace('                        if(jobState.load(std::memory_order_acquire)!=1 && flowPending)gDLSS.SpeculationProgress(f,v);','')
s=s.replace('if(!flowResolved && jobState.load(std::memory_order_acquire)!=1)gDLSS.SpeculationProgress(f,v);\n                    else if(flowResolved)','if(flowResolved)')
s=between(s,'                int slot=claimLatestMailbox(stagedSlot','                const bool real=', '                int slot=claimLatestMailbox(lastSequence);\n')
s=between(s,'                    if(earlyJob)', '                    continue;', '''                    c.mailboxes[slot].state.store(CaptureState::kFree,std::memory_order_release);c.NotifyRecycle();
''')
s=between(s,'                    // Start hardware motion','                } else {\n                    // V129', '''                    previousTime=latestTime;latestTime=timestamp;
''')
s=s.replace('                    historyReady[color]=++d.v120HistorySerial;', '''                    flowResolved=haveReal && latestTime>previousTime && latestTime-previousTime<=freq/10;
                    if(flowResolved) {
                        ID3D12CommandList* estimate[]={d.shaderMotionLists[color].Get()};
                        d.v120HistoryQueue->ExecuteCommandLists(1,estimate);
                    }
                    historyReady[color]=++d.v120HistorySerial;''')
s=s.replace('c.lastReleaseDone[slot].store(release,std::memory_order_release);\n                }\n                QueryPerformanceCounter','''c.lastReleaseDone[slot].store(release,std::memory_order_release);
                    c.mailboxes[slot].state.store(CaptureState::kFree,std::memory_order_release);c.NotifyRecycle();
                }
                QueryPerformanceCounter''')
s=s.replace('haveReal=true;dispatchHeld();','haveReal=true;')
s=between(s,'            stagedSlot=-1;', '        }\n        auto lastReport')
s=s.replace('NvOFA CUDA 4x4 FAST raw motion; confidence cost OFF; native 100% only.','8x8 D3D12 shader motion on generated frames.')
p.write_text(s)
s=p.read_text().replace('d.v117Extrapolate=multiplier_!=1;', 'd.v117Extrapolate=true;').replace('flowResolved=haveReal &&','flowResolved=multiplier_!=1 && haveReal &&')
s=s.replace('V52 CUDA-ONLY 100% NvOFA starting. NvFBC CUDA + native 4x4 FAST cost OFF; no DX12 optical-flow backend or scaled motion modes. Independent flip remains OS-selected.', 'NvFBC CUDA capture with D3D12 shader motion at one vector per 8x8 pixels.')
p.write_text(s)
p=root/'dlss_bridge.cpp'
s=p.read_text()
s=between(s,'    if (multiplier!=1) return; // D3D12', 'void DlssExperiment::', '    // The custom presenter owns all motion and color history.\n}\n\n')
p.write_text(s)
# Return the shared capture slot as soon as both color readers finish. Motion
# reads only the color-history textures and has its own completion fence.
p=root/'main.cpp'
s=p.read_text()
a=s.index('                    flowResolved=multiplier_!=1')
b=s.index('                    historyReady[color]',a)
s=s[:a]+s[b:]
needle='                    c.lastReleaseDone[slot].store(release,std::memory_order_release);\n                    c.mailboxes'
assert s.count(needle)==1
s=s.replace(needle,'''                    c.lastReleaseDone[slot].store(release,std::memory_order_release);
                    const auto pairAge=latestTime-previousTime;
                    const auto lastMotion=std::max(motionReady[0],motionReady[1]);
                    flowResolved=multiplier_!=1 && haveReal && pairAge>=freq/1000 && pairAge<=freq/10 &&
                        d.v120HistoryFence->GetCompletedValue()>=lastMotion;
                    if(flowResolved) {
                        ID3D12CommandList* estimate[]={d.shaderMotionLists[color].Get()};
                        d.v120HistoryQueue->ExecuteCommandLists(1,estimate);
                        motionReady[color]=++d.v120HistorySerial;
                        HR(d.v120HistoryQueue->Signal(d.v120HistoryFence.Get(),motionReady[color]),"8x8 shader motion ready");
                    }
                    c.mailboxes''')
p.write_text(s)
