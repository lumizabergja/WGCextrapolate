from pathlib import Path
import re
root=Path("fg/source")
assets=Path("fg/justflow-original")
def sub(s,a,b):
    assert s.count(a)==1,"temporal anchor mismatch: "+a[:160]
    return s.replace(a,b,1)
def edit(n,f):
    p=root/n;p.write_text(f(p.read_text(encoding="utf-8")),encoding="utf-8")

# A conservative temporal confidence hypothesis, independently implemented.
# No game-specific priors, no full-screen pin, no future frames. Each
# admitted real-pair prediction updates one native R8 confidence image.
# Missing predecessor, skipped pairs and resets cannot reuse stale history.
def temporal_shader(s):
    s=sub(s,"Texture2D<float> cachedWeight : register(t5);",
      "Texture2D<float> cachedWeight : register(t5);\nTexture2D<float> previousHud : register(t6);")
    s=sub(s,"RWTexture2D<float> weightOut : register(u1);",
      "RWTexture2D<float> weightOut : register(u1);\nRWTexture2D<float> hudOut : register(u2);")
    s=sub(s,"uint reuseWeights; };","uint reuseWeights; uint priorHudValid; };")
    a=s.index("[numthreads(8, 8, 1)]")
    s=s[:a]+r'''
float HudConfidence(int2 p)
{
    const int2 limit=int2(w-1,h-1);
    const float cur=gcur.Load(int3(p,0));
    const float old=gprev.Load(int3(p,0));
    const float prior=priorHudValid!=0?previousHud.Load(int3(p,0)):0;
    // High-confidence stationary edges must coexist with changing nearby
    // content. A frozen world alone cannot build new HUD confidence.
    const int2 offsets[4]={int2(-5,0),int2(5,0),int2(0,-5),int2(0,5)};
    float contrast=0,changed=0;
    [unroll] for(uint k=0;k<4;++k){
        int2 q=clamp(p+offsets[k],int2(0,0),limit);
        float c=gcur.Load(int3(q,0));
        float o=gprev.Load(int3(q,0));
        contrast=max(contrast,abs(c-cur));
        changed=max(changed,abs(c-o));
    }
    if(abs(cur-old)>3.0/255.0)return 0;
    if(contrast>.065 && changed>.035)return min(1.0,prior+.34);
    // Hold existing evidence through short periods of static scenery, but
    // allow it to decay instead of permanently freezing old UI pixels.
    return max(0.0,prior-.06);
}
'''+s[a:]
    # Initialize the full cache including native-center pixels. The old
    # early return left those texels undefined if settings were changed.
    old='''    [branch] if (radius > 0 && distancePx <= radius)
    {
        dst[id.xy] = float4(src[id.xy].rgb, 1);
        return;
    }
'''
    s=sub(s,old,"")
    s=sub(s,"        ws=StaticWeight(uv,duv);\n        weightOut[id.xy]=ws;",
      """        const float confidence=HudConfidence(int2(id.xy));
        hudOut[id.xy]=confidence;
        ws=max(StaticWeight(uv,duv),smoothstep(.65,.95,confidence));
        weightOut[id.xy]=ws;""")
    s=sub(s,"    [branch] if (ws > 0.001)",
      """    [branch] if (radius > 0 && distancePx <= radius)
    {
        dst[id.xy] = float4(src[id.xy].rgb, 1);
        return;
    }
    [branch] if (ws > 0.001)""")
    return s
p=assets/"warp-native-center.hlsl"
p.write_text(temporal_shader(p.read_text(encoding="utf-8")),encoding="utf-8")
p=assets/"warp-direct-cached.hlsl"
p.write_text(sub(p.read_text(encoding="utf-8"),"uint reuseWeights; };","uint reuseWeights; uint priorHudValid; };"),encoding="utf-8")

def extrap(s):
    s=sub(s,"computed_,weight_[2];","computed_,weight_[2],hud_[2];")
    s=sub(s,"range.NumDescriptors=6;","range.NumDescriptors=7;")
    s=sub(s,"params[1].Constants.Num32BitValues=13;","params[1].Constants.Num32BitValues=14;")
    s=sub(s,"warpRanges[1].NumDescriptors=2;","warpRanges[1].NumDescriptors=3;")
    s=sub(s,"warpRanges[1].OffsetInDescriptorsFromTableStart=6;","warpRanges[1].OffsetInDescriptorsFromTableStart=7;")
    s=sub(s,"hd.NumDescriptors=2*DlssExperiment::kMaxInputSets*2*8;","hd.NumDescriptors=2*DlssExperiment::kMaxInputSets*2*10;")
    s=sub(s,"for(auto& weight:weight_)weight=jf::Tex(dev,w_,h_,DXGI_FORMAT_R32_FLOAT);",
      """for(auto& weight:weight_)weight=jf::Tex(dev,w_,h_,DXGI_FORMAT_R32_FLOAT);
        for(auto& hud:hud_)hud=jf::Tex(dev,w_,h_,DXGI_FORMAT_R8_UNORM);""")
    s=sub(s,"hnd.ptr+=((c*DlssExperiment::kMaxInputSets+s)*2+mode)*8*stride_;",
      "hnd.ptr+=((c*DlssExperiment::kMaxInputSets+s)*2+mode)*10*stride_;")
    s=sub(s,"dev->CreateShaderResourceView(mode?weight_[c].Get():nullptr,&sd,hnd);\n            hnd.ptr+=stride_;jf::Uav(dev,computed_.Get(),hnd);",
      """dev->CreateShaderResourceView(mode?weight_[c].Get():nullptr,&sd,hnd);
            hnd.ptr+=stride_;sd.Format=DXGI_FORMAT_R8_UNORM;
            dev->CreateShaderResourceView(mode?nullptr:hud_[1-c].Get(),&sd,hnd);
            hnd.ptr+=stride_;jf::Uav(dev,computed_.Get(),hnd);""")
    s=sub(s,"dev->CreateUnorderedAccessView(mode?nullptr:weight_[c].Get(),nullptr,&wu,hnd);",
      """dev->CreateUnorderedAccessView(mode?nullptr:weight_[c].Get(),nullptr,&wu,hnd);
            hnd.ptr+=stride_;wu.Format=DXGI_FORMAT_R8_UNORM;
            dev->CreateUnorderedAccessView(mode?nullptr:hud_[c].Get(),nullptr,&wu,hnd);""")
    a=s.index('R"JFCOMPUTE(')+len('R"JFCOMPUTE(');b=s.index(')JFCOMPUTE";',a)
    s=s[:a]+temporal_shader(s[a:b])+s[b:]
    a=s.index('R"JFDIRECT(')+len('R"JFDIRECT(');b=s.index(')JFDIRECT";',a)
    s=s[:a]+sub(s[a:b],"uint reuseWeights; };","uint reuseWeights; uint priorHudValid; };")+s[b:]
    s=sub(s,"bool reuseWeights=false) {","bool reuseWeights=false,bool priorHudValid=false) {")
    s=sub(s,"UINT reuseWeights;};","UINT reuseWeights,priorHudValid;};")
    s=sub(s,"static_assert(sizeof(Constants)==52);","static_assert(sizeof(Constants)==56);")
    s=sub(s,"reuseWeights?1u:0u};","reuseWeights?1u:0u,priorHudValid?1u:0u};")
    s=sub(s,"direct.ptr+=((color*DlssExperiment::kMaxInputSets+set)*2+1)*8*stride_;",
      "direct.ptr+=((color*DlssExperiment::kMaxInputSets+set)*2+1)*10*stride_;")
    s=sub(s,"list->SetGraphicsRoot32BitConstants(1,13,&args,0);","list->SetGraphicsRoot32BitConstants(1,14,&args,0);")
    s=sub(s,"if(!reuseWeights)jf::Barrier(list,weight_[color].Get(),jf::Read,D3D12_RESOURCE_STATE_UNORDERED_ACCESS);",
      """if(!reuseWeights){
            jf::Barrier(list,weight_[color].Get(),jf::Read,D3D12_RESOURCE_STATE_UNORDERED_ACCESS);
            jf::Barrier(list,hud_[color].Get(),jf::Read,D3D12_RESOURCE_STATE_UNORDERED_ACCESS);
        }""")
    s=sub(s,"handle.ptr+=((color*DlssExperiment::kMaxInputSets+set)*2+(reuseWeights?1u:0u))*8*stride_;",
      "handle.ptr+=((color*DlssExperiment::kMaxInputSets+set)*2+(reuseWeights?1u:0u))*10*stride_;")
    s=sub(s,"list->SetComputeRoot32BitConstants(1,13,&args,0);","list->SetComputeRoot32BitConstants(1,14,&args,0);")
    s=sub(s,"if(!reuseWeights)jf::Barrier(list,weight_[color].Get(),D3D12_RESOURCE_STATE_UNORDERED_ACCESS,jf::Read);",
      """if(!reuseWeights){
            jf::Barrier(list,weight_[color].Get(),D3D12_RESOURCE_STATE_UNORDERED_ACCESS,jf::Read);
            jf::Barrier(list,hud_[color].Get(),D3D12_RESOURCE_STATE_UNORDERED_ACCESS,jf::Read);
        }""")
    s=sub(s,"ID3D12Resource* Flow(UINT i)const{return flowHistory_[i].Get();}",
      """ID3D12Resource* Flow(UINT i)const{return flowHistory_[i].Get();}
    ID3D12Resource* Hud(UINT i)const{return hud_[i].Get();}""")
    return s
edit("v117_extrapolation.h",extrap)

# Add a second read-only input to the existing mask compute helper, without
# changing existing gray/grid call sites. Native confidence is conservatively
# ORed into the original LateWarp mask at its existing 4x4 mask resolution.
def mask_shader(s):
    s=sub(s,"Texture2D<float2>  mv  : register(t0);",
      "Texture2D<float2>  mv  : register(t0);\nTexture2D<float> hud : register(t1);")
    s=sub(s,"float gx, gy; };","float gx, gy; uint hudValid; };")
    s=sub(s,"    dst[id.xy] = hold;",
      """    if(hudValid!=0){
        const int2 base=int2(id.xy)*4;
        [unroll] for(int yy=0;yy<4;++yy)
            [unroll] for(int xx=0;xx<4;++xx){
                int2 q=clamp(base+int2(xx,yy),int2(0,0),int2(ww-1,wh-1));
                if(hud.Load(int3(q,0))>=.65)hold=1;
            }
    }
    dst[id.xy] = hold;""")
    return s
def helper(s):
    s=sub(s,"UINT stride_{},n_{};","UINT stride_{},n_{},srvs_{1};")
    s=sub(s,"UINT constants,UINT tables){","UINT constants,UINT tables,UINT srvs=1){")
    s=sub(s,"n_=constants;D3D12_DESCRIPTOR_RANGE","n_=constants;srvs_=srvs;D3D12_DESCRIPTOR_RANGE")
    s=sub(s,"ranges[0].NumDescriptors=1;","ranges[0].NumDescriptors=srvs_;")
    s=sub(s,"ranges[1].OffsetInDescriptorsFromTableStart=1;","ranges[1].OffsetInDescriptorsFromTableStart=srvs_;")
    s=sub(s,"hd.NumDescriptors=tables*2;","hd.NumDescriptors=tables*(srvs_+1);")
    s=sub(s,"ID3D12Resource* dst){auto h=heap_->GetCPUDescriptorHandleForHeapStart();h.ptr+=SIZE_T(i)*2*stride_;Srv(d,src,h);h.ptr+=stride_;Uav(d,dst,h);}",
      """ID3D12Resource* dst,ID3D12Resource* src2=nullptr){auto h=heap_->GetCPUDescriptorHandleForHeapStart();h.ptr+=SIZE_T(i)*(srvs_+1)*stride_;Srv(d,src,h);h.ptr+=stride_;if(srvs_==2){Srv(d,src2,h);h.ptr+=stride_;}Uav(d,dst,h);}""")
    s=sub(s,"gpu.ptr+=UINT64(i)*2*stride_;","gpu.ptr+=UINT64(i)*(srvs_+1)*stride_;")
    a=s.index('inline constexpr char nowarpShader[]=R"JFHLSL(')+len('inline constexpr char nowarpShader[]=R"JFHLSL(');b=s.index(')JFHLSL";',a)
    return s[:a]+mask_shader(s[a:b])+s[b:]
edit("jf_original.h",helper)
p=assets/"nowarp.hlsl";p.write_text(mask_shader(p.read_text(encoding="utf-8")),encoding="utf-8")
def late(s):
    s=sub(s,"UINT64 maskGeneration_[2]{};","UINT64 maskGeneration_[2]{};bool maskHudValid_[2]{};")
    s=sub(s,"maskGeneration_[0]=maskGeneration_[1]=0;","maskGeneration_[0]=maskGeneration_[1]=0;maskHudValid_[0]=maskHudValid_[1]=false;")
    s=sub(s,"ID3D12Resource* flow0,ID3D12Resource* flow1) {","ID3D12Resource* flow0,ID3D12Resource* flow1,ID3D12Resource* hud0,ID3D12Resource* hud1) {")
    s=sub(s,"maskPass_.Init(dev,jf::nowarpShader,6,2);","maskPass_.Init(dev,jf::nowarpShader,7,2,2);")
    s=sub(s,"maskPass_.Bind(dev,i,i?flow1:flow0,mask_[i].Get());","maskPass_.Bind(dev,i,i?flow1:flow0,mask_[i].Get(),i?hud1:hud0);")
    s=sub(s,"UINT64 maskGeneration){","UINT64 maskGeneration,bool temporalHudReady){")
    s=sub(s,"struct {UINT ww,wh,mw,mh;float gx,gy;} constants{workW_,workH_,maskW_,maskH_,p.historyX,p.historyY};",
      """struct {UINT ww,wh,mw,mh;float gx,gy;UINT hudValid;} constants{workW_,workH_,maskW_,maskH_,p.historyX,p.historyY,temporalHudReady?1u:0u};""")
    s=sub(s,"if(maskGeneration_[flowIndex]!=maskGeneration||maskGeneration==0){",
      "if(maskGeneration_[flowIndex]!=maskGeneration||maskGeneration==0||maskHudValid_[flowIndex]!=temporalHudReady){")
    s=sub(s,"maskGeneration_[flowIndex]=maskGeneration;","maskGeneration_[flowIndex]=maskGeneration;maskHudValid_[flowIndex]=temporalHudReady;")
    return s
edit("v130_protected_warp.h",late)
def main(s):
    s=sub(s,"d.extrapolator.Flow(0),d.extrapolator.Flow(1));",
      "d.extrapolator.Flow(0),d.extrapolator.Flow(1),d.extrapolator.Hud(0),d.extrapolator.Hud(1));")
    s=sub(s,"UINT64 jfWeightGeneration[2]{};","UINT64 jfWeightGeneration[2]{};LONGLONG jfHudTime[2]{};")
    s=sub(s,"ramHistory.Clear();jfValid[0]","ramHistory.Clear();jfWeightGeneration[0]=jfWeightGeneration[1]=0;jfHudTime[0]=jfHudTime[1]=0;jfValid[0]")
    s=sub(s,"priorScale,true,reuseWeights);",
      """priorScale,true,reuseWeights,
                        previousTime>0&&jfHudTime[1-color]==previousTime);""")
    s=sub(s,"jfWeightGeneration[color]=motionReady[color];",
      "jfWeightGeneration[color]=motionReady[color];jfHudTime[color]=latestTime;")
    s=sub(s,"jfFlow>=0?jfObserved[jfFlow]:0);",
      """jfFlow>=0?jfObserved[jfFlow]:0,
                        jfFlow>=0 && jfHudTime[jfFlow]==latestTime && jfT1[jfFlow]==latestTime &&
                        jfWeightGeneration[jfFlow]==motionReady[jfFlow] &&
                        d.v129SpecFence->GetCompletedValue()>=specDone);""")
    # Avoid keeping stale event-registration values after mailbox wakes.
    s=sub(s,"                    if(fence->GetCompletedValue()>=value)return;",
      """                    const auto complete=fence->GetCompletedValue();
                    if(armedPredictionValues[queue] && complete>=armedPredictionValues[queue]){
                        armedPredictionValues[queue]=0;ResetEvent(d.predictionEvents[queue]);
                    }
                    if(complete>=value)return;""")
    return s
edit("main.cpp",main)

# The WMMA residual model and output are unchanged. A block now covers
# 64 adjacent vectors in a single row, removing per-vector division and
# remainder by the grid width. Tail lanes use the last valid row pixel.
def tensor(ptx):
    a=ptx.index(" mov.u32 %r7,%ctaid.x;")
    b=ptx.index(" mov.u32 %r14,features;",a)
    return ptx[:a]+''' mov.u32 %r7,%ctaid.x;
 mad.lo.u32 %r8,%r7,64,%r6;
 mad.lo.u32 %r8,%r5,16,%r8;
 setp.lt.u32 %p0,%r8,%r1;
 setp.lt.u32 %p1,%r4,16;
 and.pred %p2,%p0,%p1;
 sub.u32 %r10,%r1,1;
 min.u32 %r12,%r8,%r10;
 mov.u32 %r13,%ctaid.y;
 mad.lo.u32 %r8,%r13,%r1,%r8;
'''+ptx[b:]
def cuda(s):
    a=s.index('R"JFTENSOR(')+len('R"JFTENSOR(');b=s.index(')JFTENSOR";',a)
    s=s[:a]+tensor(s[a:b])+s[b:]
    return sub(s,"(w*h+63)/64,1,1,128,1,1,0,cudaOutputStream_,args,nullptr)",
      "(w+63)/64,h,1,128,1,1,0,cudaOutputStream_,args,nullptr)")
edit("nvof_cuda_bridge.cpp",cuda)
edit("jf_tensor_refine.ptx",tensor)
print("Temporal HUD confidence fused with first admitted protection cache; temporal no-warp mask; row-tiled Tensor kernel; completed-fence event rearming.")
