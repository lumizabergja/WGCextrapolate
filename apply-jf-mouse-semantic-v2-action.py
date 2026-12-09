from pathlib import Path
import re
root=Path("fg/source")
def sub(s,a,b):
    assert s.count(a)==1, f"V2 Action anchor mismatch ({s.count(a)}): {a[:160]}"
    return s.replace(a,b,1)
# Reuse the existing descriptor/fence ownership from the compiled V1 build.
p=root/"mouse-semantic-v1.h"
s=p.read_text(encoding="utf-8")
s=sub(s,"Stages=12, TableSize=11, FloatCount=27520","Stages=21, TableSize=12, FloatCount=48512")
a=s.index("    static constexpr Layer Layers[Stages]=")
b=s.index("    struct Constants",a)
s=s[:a]+'''    static constexpr Layer Layers[Stages]={
        {0,8,1,1,0,0,0,0,-1,false},              // 0 input
        {8,24,3,1,0,1728,1,1,0,false},           // encoder
        {24,32,3,1,1752,8664,1,1,1,false},
        {32,32,3,2,8696,17912,1,1,2,false},
        {32,24,3,1,17944,24856,1,1,3,false},
        {24,5,1,1,24880,25000,0,1,4,false},       // 5 coarse masks
        {0,10,1,1,0,0,0,2,-1,true},
        {10,12,3,1,25005,26085,1,1,6,true},
        {12,12,3,1,26097,27393,1,1,7,true},
        {12,5,1,1,27405,27465,0,1,8,true},       // 9 detail masks
        {0,19,1,1,0,0,0,4,-1,false},             // 10 decoder inputs
        {10,32,1,1,27470,27790,1,5,-1,false},    // 11 action MLP
        {32,144,1,1,27822,32430,0,5,11,false},   // 12 affine mods
        {19,24,3,1,32574,36678,3,1,10,false},
        {24,24,3,2,36702,41886,4,1,13,false},
        {24,24,3,1,41910,47094,5,1,14,false},
        {24,10,1,1,47118,47358,0,1,15,false},    // 16 learned reconstruction field
        {0,10,1,1,0,0,0,6,-1,true},              // 17 prediction detail input
        {10,12,3,1,47368,48448,1,1,17,true},
        {12,4,1,1,48460,48508,0,1,18,true},
        {0,1,1,1,0,0,0,3,19,true}};             // native output
'''+s[b:]
a=s.index('R"SEMANTIC(')+len('R"SEMANTIC(')
b=s.index(')SEMANTIC";',a)
s=s[:a]+"\n"+Path("mouse-semantic-v2-action.hlsl").read_text(encoding="utf-8")+s[b:]
s=sub(s,"const UINT dw=render?sw_:(l.detail?aw_:cw_),dh=render?sh_:(l.detail?ah_:ch_);",
      "const UINT dw=render?sw_:(l.op==5?1:(l.detail?aw_:cw_)),dh=render?sh_:(l.op==5?1:(l.detail?ah_:ch_));")
s=sub(s,"aw_=std::min(320u,w);aw_=std::max(32u,aw_&~1u);",
'''// Match the small training scale; optional 88-256 wide analysis.
        wchar_t extent[16]{};unsigned requested=128;
        if(GetEnvironmentVariableW(L"FG_SEMANTIC_WIDTH",extent,16))requested=unsigned(_wtoi(extent));
        aw_=std::min(std::clamp(requested,88u,256u),w);aw_=std::max(32u,aw_&~1u);''')
s=sub(s,'L"semantic-weights.bin"','L"v2-action-weights.bin"')
s=s.replace("semantic-weights.bin","v2-action-weights.bin")
s=sub(s,"count_[j]=(l.detail?aw_*ah_:cw_*ch_)*l.co;","count_[j]=(l.op==5?1:(l.detail?aw_*ah_:cw_*ch_))*l.co;")
s=sub(s,"range[0].NumDescriptors=9;","range[0].NumDescriptors=10;")
s=sub(s,"range[1].OffsetInDescriptorsFromTableStart=9;","range[1].OffsetInDescriptorsFromTableStart=10;")
s=sub(s,"StructuredSrv(dev,(j==7||render)?feature_[5].Get():nullptr,count_[5],hnd);",
    "StructuredSrv(dev,(j==6||j==10||j==17||render)?feature_[5].Get():nullptr,count_[5],hnd);")
s=sub(s,"StructuredSrv(dev,render?feature_[6].Get():nullptr,count_[6],hnd);",
    "StructuredSrv(dev,(j==17||render)?feature_[16].Get():nullptr,count_[16],hnd);")
s=sub(s,"StructuredSrv(dev,render?feature_[10].Get():nullptr,count_[10],hnd);",
    "StructuredSrv(dev,(j==10||j==17||render)?feature_[9].Get():nullptr,count_[9],hnd);")
s=sub(s,"ImageSrv(dev,render?protection[c]:nullptr,DXGI_FORMAT_R32_FLOAT,hnd);hnd.ptr+=stride_;",
    """ImageSrv(dev,render?protection[c]:nullptr,DXGI_FORMAT_R32_FLOAT,hnd);hnd.ptr+=stride_;
            StructuredSrv(dev,(j>=13&&j<=15)?feature_[12].Get():nullptr,count_[12],hnd);hnd.ptr+=stride_;""")
s=sub(s,"for(UINT j=0;j<Stages-1;++j)Dispatch(list,color,j,0,0,0,0,0,center,outW,outH);",
    "for(UINT j=0;j<10;++j)Dispatch(list,color,j,0,0,0,0,0,center,outW,outH);")
s=sub(s,"Dispatch(list,color,Stages-1,ox,oy,mx,my,horizon,center,outW,outH);",
    "for(UINT j=10;j<Stages;++j)Dispatch(list,color,j,ox,oy,mx,my,horizon,center,outW,outH);")
s=sub(s,"bool Enabled() const{return enabled_;}","bool Enabled() const{return enabled_;}\n    void Cancel(){pending_=false;}")
# The shader reads all weights each dispatch. This is a correctness-first
# FP32 reference backend, not an optimized Tensor Core implementation.
s=sub(s,"#include <filesystem>","#include <filesystem>\n#include <algorithm>\n#include <cstdlib>")
p.write_text(s,encoding="utf-8")
p=root/"v117_extrapolation.h"
s=p.read_text(encoding="utf-8")
s=sub(s,"    void SemanticSubmitted(){semantic_.Submitted();}",
      "    bool SemanticEnabled() const{return semantic_.Enabled();}\n    void SemanticSubmitted(){semantic_.Submitted();}")
# Once a valid pair exists, use the learned decoder at all horizons, including
# zero command. Never silently substitute the old extrapolation shader.
s=sub(s,"if(semantic_.Enabled() && semanticGeneration && reuseWeights && horizon>0.f){",
    """semantic_.Cancel();
        if(semantic_.Enabled()){
            if(!semanticGeneration || !reuseWeights)throw std::runtime_error("V2 Action requires a completed real pair and NVOFA field.");""")
# Blit root was inherited from V1. It only needs original twelve values.
s=sub(s,"list->SetGraphicsRootDescriptorTable(0,semanticHandle);\n            list->SetGraphicsRoot32BitConstants(1,22,&args,0);",
      "list->SetGraphicsRootDescriptorTable(0,semanticHandle);\n            list->SetGraphicsRoot32BitConstants(1,12,&args,0);")
p.write_text(s,encoding="utf-8")
p=root/"main.cpp"
s=p.read_text(encoding="utf-8")
# Extend the real-pair-based scheduler, without changing any resource
# ownership, GPU fence, real-frame arbitration or swap-chain credits.
# A new real capture still refreshes history first, but we never stop
# generating solely because a future frame has not arrived.
a=s.index("                // V129: launch one prediction")
b=s.index("                // Anchor pacing to the actual Present call",a)
q=s[a:b]
q=q.replace("                // V129: launch one prediction",
    """                const bool continuousAction=d.extrapolator.SemanticEnabled() && v130WarpEnabled_;
                const bool validActionPair=previousTime>0 && motionReady[color]!=0 &&
                    jfWeightGeneration[color]==motionReady[color] && jfHudTime[color]==latestTime;
                const bool canPredict=continuousAction ? validActionPair : synthetic<generatedLimit;
                if(d.extrapolator.SemanticEnabled() && !continuousAction)
                    throw std::runtime_error("V2 Action requires Mouse-driven extrapolation enabled.");
                // V129: launch one prediction""",1)
# Remove the old stale-real-frame guard; retain it only for legacy mode.
q=q.replace("if(!realReady && haveReal && !multiplier_ && v130WarpEnabled_ &&",
            "if(!continuousAction && !realReady && haveReal && !multiplier_ && v130WarpEnabled_ &&")
# Replace old fixed-per-pair budget and predicted real arrival stalls, not fences.
q=q.replace("synthetic<generatedLimit","canPredict").replace("synthetic>=generatedLimit","!canPredict")
# Restore the definition after bulk replacement.
q=sub(q,"const bool canPredict=continuousAction ? validActionPair : canPredict;",
      "const bool canPredict=continuousAction ? validActionPair : synthetic<generatedLimit;")
q=q.replace("!nearReal(now.QuadPart)","(continuousAction || !nearReal(now.QuadPart))")
q=q.replace("!nearReal(finalNow.QuadPart)","(continuousAction || !nearReal(finalNow.QuadPart))")
q=q.replace("if(nearReal(now.QuadPart))","if(!continuousAction && nearReal(now.QuadPart))")
q=q.replace("&& nearReal(now.QuadPart))","&& !continuousAction && nearReal(now.QuadPart))")
q=q.replace("if(!v130WarpEnabled_) {if(nearReal(finalNow.QuadPart))","if(!v130WarpEnabled_ && !continuousAction) {if(nearReal(finalNow.QuadPart))")
# Use elapsed wall time from anchor rather than an ordinal within a fixed
# multiplier. Clamp the trained temporal input, not the number of frames.
anchor="alpha=std::min(fraction*intelScale[color],float(v133::SafeMotionWindow(delta,freq))/float(delta));"
q=sub(q,anchor,anchor+'''
                            if(continuousAction)alpha=std::clamp(float(elapsed)/float(delta),0.f,6.f);''')
# Keep the read-only calibrated mouse model, but use its most recent
# available fit even while the median observation for this pair is pending.
q=sub(q,"if(v130WarpEnabled_ && jfValid[color] &&\n                       jfT1[color]==latestTime && jfObserved[color]==motionReady[color]){",
      "if(v130WarpEnabled_ && (continuousAction || (jfValid[color] &&\n                       jfT1[color]==latestTime && jfObserved[color]==motionReady[color]))){")
# Historical scene displacement only if current observation is matched.
q=sub(q,"oldYaw=atanf(jfMedianX[color]*2.f*tx/float(d.sourceWidth));\n                            oldPitch=atanf(jfMedianY[color]*2.f*ty/float(d.sourceHeight));",
      """if(jfValid[color] && jfT1[color]==latestTime && jfObserved[color]==motionReady[color]){
                                oldYaw=atanf(jfMedianX[color]*2.f*tx/float(d.sourceWidth));
                                oldPitch=atanf(jfMedianY[color]*2.f*ty/float(d.sourceHeight));
                            }""")
# Bound command to the range of the trained model, not the old 24px warp cap.
q=sub(q,"jf::BoundWarp(sx,sy,float(d.height),cap);",
      """if(continuousAction){
                                sx=std::clamp(sx,-.30f*float(d.width),.30f*float(d.width));
                                sy=std::clamp(sy,-.30f*float(d.height),.30f*float(d.height));
                            }else jf::BoundWarp(sx,sy,float(d.height),cap);""")
s=s[:a]+q+s[b:]
# Set output cadence to monitor target even if fixed multiplier was selected.
# Existing dynamic-mode step already equals minStep.
s=sub(s,"nextSynthetic=lastSubmit+step;","if(d.extrapolator.SemanticEnabled())step=minStep;\n                    nextSynthetic=lastSubmit+step;")
p.write_text(s,encoding="utf-8")
print("V2 Action: learned decoder, continuous real-pair prediction, native reconstruction. CPU/GPU synchronization preserved.")
