from pathlib import Path
root=Path("fg/source")
def sub(s,a,b):
    assert s.count(a)==1, f"V3 anchor mismatch ({s.count(a)}): {a[:160]}"
    return s.replace(a,b,1)
p=root/"mouse-semantic-v1.h"
s=p.read_text(encoding="utf-8")
s=sub(s,"Stages=21, TableSize=12, FloatCount=48512","Stages=19, TableSize=16, FloatCount=71052")
a=s.index("    static constexpr Layer Layers[Stages]=")
b=s.index("    struct Constants",a)
s=s[:a]+'''    static constexpr Layer Layers[Stages]={
        {0,32,1,1,0,0,0,0,-1,false},               // pixel unshuffle
        {32,20,3,1,0,5760,1,1,0,false},            // anchor conv
        {20,20,3,2,5780,9380,1,1,1,false},
        {20,20,3,1,9400,13000,2,1,2,false},        // recurrent state
        {12,32,1,1,13020,13404,1,5,-1,false},      // action MLP
        {32,120,1,1,13436,17276,0,5,4,false},
        {46,40,3,1,17396,33956,3,2,-1,false},      // gates
        {46,20,3,2,33996,42276,4,3,-1,false},      // candidate
        {0,20,1,1,0,0,0,7,7,false},               // new hidden state
        {40,20,3,1,42296,49496,5,4,8,false},       // decoder
        {20,20,3,2,49516,53116,6,1,9,false},
        {20,12,3,1,53136,55296,0,1,10,false},      // RGB residual
        {20,20,3,1,55308,58908,0,1,10,false},      // semantic logits
        {6,96,1,1,58928,59504,1,6,-1,false},       // kernel MLP
        {96,96,1,1,59600,68816,1,6,13,false},
        {96,22,1,1,68912,71024,0,6,14,false},
        {0,3,1,1,0,0,0,9,-1,true},               // native horizontal learned filter
        {0,20,1,1,0,0,0,8,8,false},              // commit state to feature 3
        {0,1,1,1,0,0,0,10,-1,true}};             // native vertical filter + residual
'''+s[b:]
a=s.index('R"SEMANTIC(')+len('R"SEMANTIC(')
b=s.index(')SEMANTIC";',a)
s=s[:a]+"\n"+Path("continuous-control-v3.hlsl").read_text(encoding="utf-8")+s[b:]
s=sub(s,"    UINT64 pendingGeneration_{},cacheGeneration_{};",
      """    UINT64 pendingGeneration_{},cacheGeneration_{};
    float lastX_=0,lastY_=0,lastT_=0,pendingX_=0,pendingY_=0,pendingT_=0;""")
s=sub(s,"const UINT dw=render?sw_:(l.op==5?1:(l.detail?aw_:cw_)),dh=render?sh_:(l.op==5?1:(l.detail?ah_:ch_));",
      """const bool native=render||stage==16,mlp=l.op==5||l.op==6;
        const UINT dw=native?sw_:(mlp?1:cw_),dh=native?sh_:(mlp?1:ch_);""")
s=sub(s,"ID3D12Resource* dest=render?output_:feature_[stage].Get();",
      "ID3D12Resource* dest=render?output_:feature_[stage==17?3:stage].Get();")
a=s.index("        // Match the small training scale;")
b=s.index("        wchar_t exe[",a)
s=s[:a]+"""        // Preserve exact training width/height for the recurrent network.
        // Native output uses interpolated residual/logits and native learned filtering.
        aw_=64;ah_=48;cw_=aw_/2;ch_=ah_/2;
"""+s[b:]
s=s.replace("v2-action-weights.bin","v3-control-weights.bin")
s=sub(s,"count_[j]=(l.op==5?1:(l.detail?aw_*ah_:cw_*ch_))*l.co;feature_[j]=Feature(dev,count_[j]);",
      "count_[j]=(j==16?sw_*sh_:((l.op==5||l.op==6)?1:cw_*ch_))*l.co;if(j!=17)feature_[j]=Feature(dev,count_[j]);")
s=sub(s,"range[0].NumDescriptors=10;","range[0].NumDescriptors=14;")
s=sub(s,"range[1].OffsetInDescriptorsFromTableStart=10;","range[1].OffsetInDescriptorsFromTableStart=14;")
a=s.index("            StructuredSrv(dev,l.input>=0")
b=s.index("            D3D12_UNORDERED_ACCESS_VIEW_DESC u",a)
s=s[:a]+'''            auto featureSrv=[&](int f){
                StructuredSrv(dev,f>=0?feature_[f].Get():nullptr,f>=0?count_[f]:1,hnd);hnd.ptr+=stride_;
            };
            featureSrv(l.input);                                // t3
            featureSrv(j==6||j==7||j==9?2:-1);                  // t4
            StructuredSrv(dev,weights_.Get(),FloatCount,hnd);hnd.ptr+=stride_; // t5
            featureSrv(j==6||j==7||j==8?3:-1);                  // t6
            featureSrv(j==7||j==8?6:-1);                        // t7
            ImageSrv(dev,render?protection[c]:nullptr,DXGI_FORMAT_R32_FLOAT,hnd);hnd.ptr+=stride_; // t8
            featureSrv(j==7||j==9||j==10?5:-1);                 // t9
            featureSrv(render?11:-1);                           // t10
            featureSrv(render?12:-1);                           // t11
            featureSrv(j==16||render?15:-1);                    // t12
            featureSrv(render?16:-1);                           // t13
            const UINT target=j==17?3:j;
            StructuredUav(dev,render?nullptr:feature_[target].Get(),render?1:count_[target],hnd);hnd.ptr+=stride_;
'''+s[b:]
a=s.index("        if(!generation||cacheGeneration_")
b=s.index("    // Called only",a)
s=s[:a]+'''        const bool fresh=!generation||cacheGeneration_!=generation||cacheColor_!=color;
        if(fresh){
            for(UINT j=0;j<4;++j)Dispatch(list,color,j,0,0,0,0,0,0,outW,outH);
        }
        // mx/my are calibrated cumulative screen displacements from the
        // newest real observation, in native image pixels. The recurrent
        // model takes incremental and accumulated analysis-space commands.
        const float x=mx*float(aw_)/float(sw_),y=my*float(ah_)/float(sh_);
        const float dt=std::clamp(horizon-(fresh?0.f:lastT_),.001f,1.f);
        const float dx=x-(fresh?0.f:lastX_),dy=y-(fresh?0.f:lastY_);
        const float elapsed=std::min(std::max(horizon,0.f),6.f);
        for(UINT j=4;j<Stages;++j)Dispatch(list,color,j,dx,dy,x,y,dt,elapsed,outW,outH);
        pending_=true;pendingGeneration_=generation;pendingColor_=color;
        pendingX_=x;pendingY_=y;pendingT_=horizon;
    }
'''+s[b:]
s=sub(s,"if(pending_){cacheGeneration_=pendingGeneration_;cacheColor_=pendingColor_;pending_=false;}",
      "if(pending_){cacheGeneration_=pendingGeneration_;cacheColor_=pendingColor_;lastX_=pendingX_;lastY_=pendingY_;lastT_=pendingT_;pending_=false;}")
p.write_text(s,encoding="utf-8")
# Avoid atan/tan conversion entirely for the V3 model. The calibrated
# screen displacement is used directly as neural action conditioning.
p=root/"v117_extrapolation.h"
s=p.read_text(encoding="utf-8")
a=s.index("            float ox=0,oy=0,mx=0,my=0;")
b=s.index("            // Reuse the existing native-resolution",a)
s=s[:a]+'''            semantic_.Run(list,color,semanticGeneration,0,0,
                mouseControl?mouseYaw:0.f,mouseControl?mousePitch:0.f,horizon,0.f,outW,outH);
'''+s[b:]
s=s.replace("V2 Action requires a completed real pair and NVOFA field.","V3 Control requires a completed real pair and NVOFA field.")
p.write_text(s,encoding="utf-8")
p=root/"main.cpp"
s=p.read_text(encoding="utf-8")
s=sub(s,"if(continuousAction)alpha=std::clamp(float(elapsed)/float(delta),0.f,6.f);",
      "if(continuousAction)alpha=std::max(0.f,float(elapsed)/float(delta));")
s=sub(s,"mouseYaw=atanf(-sx*2.f*tx/float(d.width));\n                            mousePitch=atanf(-sy*2.f*ty/float(d.height));",
      """if(continuousAction){mouseYaw=sx;mousePitch=sy;}
                            else{
                                mouseYaw=atanf(-sx*2.f*tx/float(d.width));
                                mousePitch=atanf(-sy*2.f*ty/float(d.height));
                            }""")
s=s.replace("V2 Action requires Mouse-driven extrapolation enabled.","V3 Control requires Mouse-driven extrapolation enabled.")
p.write_text(s,encoding="utf-8")
print("V3 recurrent generator installed: independent ticks within a completed real pair, learned convolution, native reconstruction.")
