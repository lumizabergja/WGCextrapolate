from pathlib import Path
import os
root=Path("fg/source")
assert os.environ["FG_BUILD_VARIANT"]=="nvofa2"
def sub(s,a,b):
    assert s.count(a)==1, f"MouseSemantic anchor mismatch ({s.count(a)}): {a[:180]}"
    return s.replace(a,b,1)
shader=Path("mouse-semantic-v1.hlsl").read_text(encoding="utf-8")
header=Path("mouse-semantic-v1.h").read_text(encoding="utf-8")
(root/"mouse-semantic-v1.h").write_text(sub(header,"// SHADER_PLACEHOLDER",shader),encoding="utf-8")
p=root/"v117_extrapolation.h"
s=p.read_text(encoding="utf-8")
s=sub(s,"#pragma once","#pragma once\n#include \"mouse-semantic-v1.h\"")
s=sub(s,"class V117Extrapolator {","class V117Extrapolator {\n    jf::MouseSemantic semantic_;")
anchor='HR(dev->CreateGraphicsPipelineState(&p,IID_PPV_ARGS(&directPSO_)),"JustFlow direct cached PSO");'
s=sub(s,anchor,anchor+'''
        ID3D12Resource* semanticColors[]={color_[0].Get(),color_[1].Get()};
        ID3D12Resource* semanticFlows[]={flowHistory_[0].Get(),flowHistory_[1].Get()};
        ID3D12Resource* semanticProtect[]={weight_[0].Get(),weight_[1].Get()};
        semantic_.Init(dev,w_,h_,semanticColors,semanticFlows,semanticProtect,computed_.Get());''')
s=sub(s,"    void Draw(ID3D12GraphicsCommandList* list,","    void SemanticSubmitted(){semantic_.Submitted();}\n    void Draw(ID3D12GraphicsCommandList* list,")
s=sub(s,"float oldYaw=0,float oldPitch=0,float tanX=1,float tanY=1) {",
    "float oldYaw=0,float oldPitch=0,float tanX=1,float tanY=1,UINT64 semanticGeneration=0) {")
s=sub(s,"        if(reuseWeights && outW==w_ && outH==h_){",'''        if(semantic_.Enabled() && semanticGeneration && reuseWeights && horizon>0.f){
            // Existing mouse calibration yields forward picture displacement.
            // Convert the direct mouse camera angles back to source-pixel units.
            float ox=0,oy=0,mx=0,my=0;
            if(mouseControl){
                ox=-tanf(oldYaw)*float(w_)/(2.f*tanX);
                oy=-tanf(oldPitch)*float(h_)/(2.f*tanY);
                mx=-tanf(mouseYaw)*float(w_)/(2.f*tanX);
                my=-tanf(mousePitch)*float(h_)/(2.f*tanY);
            }
            semantic_.Run(list,color,semanticGeneration,ox,oy,mx,my,horizon,float(jf::centerRadius),outW,outH);
            // Reuse the existing native-resolution presentation pipeline.
            Transition(list,back,D3D12_RESOURCE_STATE_PRESENT,D3D12_RESOURCE_STATE_RENDER_TARGET);
            list->SetPipelineState(pso_.Get());list->SetGraphicsRootSignature(pureRoot_.Get());
            ID3D12DescriptorHeap* semanticHeaps[]={blitHeap_.Get()};list->SetDescriptorHeaps(1,semanticHeaps);
            auto semanticHandle=blitHeap_->GetGPUDescriptorHandleForHeapStart();semanticHandle.ptr+=color*2*stride_;
            list->SetGraphicsRootDescriptorTable(0,semanticHandle);
            list->SetGraphicsRoot32BitConstants(1,22,&args,0);
            D3D12_VIEWPORT vp{0,0,float(outW),float(outH),0,1};D3D12_RECT sc{0,0,LONG(outW),LONG(outH)};
            list->RSSetViewports(1,&vp);list->RSSetScissorRects(1,&sc);list->OMSetRenderTargets(1,&rtv,FALSE,nullptr);
            list->IASetPrimitiveTopology(D3D_PRIMITIVE_TOPOLOGY_TRIANGLELIST);list->DrawInstanced(3,1,0,0);
            Transition(list,back,D3D12_RESOURCE_STATE_RENDER_TARGET,D3D12_RESOURCE_STATE_PRESENT);
            return;
        }
        if(reuseWeights && outW==w_ && outH==h_){''')
p.write_text(s,encoding="utf-8")
p=root/"main.cpp"
s=p.read_text(encoding="utf-8")
s=sub(s,"mouseControl,mouseYaw,mousePitch,oldYaw,oldPitch,tx,ty);",
    "mouseControl,mouseYaw,mousePitch,oldYaw,oldPitch,tx,ty,previousTime>0?motionReady[color]:0);")
s=sub(s,"                        specDone=++d.v129SpecSerial;",
    "                        d.extrapolator.SemanticSubmitted();\n                        specDone=++d.v129SpecSerial;")
p.write_text(s,encoding="utf-8")
print("MouseSemantic V1 native GPU integration: NVOFA2, five classes, per-real-pair encoder, direct mouse-conditioned native reconstruction.")
