from pathlib import Path
import re
root=Path("fg/source")
assets=Path("fg/justflow-original")
def one(s,a,b):
    if s.count(a)!=1: raise RuntimeError("V12 temporal geometry anchor: "+a[:150]+" count="+str(s.count(a)))
    return s.replace(a,b,1)
def edit(p,f):
    p.write_text(f(p.read_text(encoding="utf-8")),encoding="utf-8")
edit(root/"jf_original.h",lambda s:one(s,"inline bool historicalReconstruction=true;","inline bool historicalReconstruction=true;\ninline bool temporalGeometry=true;"))
edit(root/"main.cpp",lambda s:one(s,'    jf::historicalReconstruction=GetPrivateProfileIntW(L"LateWarp",L"historical_reconstruction",1,mouseIni.c_str())!=0;',
    '    jf::historicalReconstruction=GetPrivateProfileIntW(L"LateWarp",L"historical_reconstruction",1,mouseIni.c_str())!=0;\n    jf::temporalGeometry=GetPrivateProfileIntW(L"LateWarp",L"temporal_geometry",1,mouseIni.c_str())!=0;'))
edit(Path("fg/FrameWarp.ini"),lambda s:one(s,"historical_reconstruction=1",
    "historical_reconstruction=1\n; V12 temporal AI depth and bounded foreground history. 0 = V11 behavior.\ntemporal_geometry=1"))

# Three inference buffers: current, prior and one available writer.
# Publication is a single atomic snapshot, so the reader never sees
# a mismatched pair. The presentation thread is the only producer and
# updates per-bank GPU-read fences before the next Capture admission.
def depth(s):
    s=one(s,"std::array<Bank,2> banks_;","std::array<Bank,3> banks_;")
    s=one(s,"std::atomic<int> published_{-1};","std::atomic<int> published_{-1}; // current low 2 bits, prior+1 high bits\n    bool temporalEnabled_=false;\n    static int Current(int p){return p<0?-1:p&3;}\n    static int Previous(int p){return p<0?-1:(p>>2)-1;}")
    s=one(s,"published_.store(b,std::memory_order_release);",
          """const int old=Current(published_.load(std::memory_order_relaxed));
                published_.store(b|((old+1)<<2),std::memory_order_release);""")
    s=one(s,"int b=published_.load(std::memory_order_acquire)==0?1:0;\n        if(fence->GetCompletedValue()<banks_[b].lastRead)return;",
          """const int pair=published_.load(std::memory_order_acquire);
        int b=-1;
        for(int k=0;k<3;++k){
            if(k!=Current(pair)&&k!=Previous(pair)&&fence->GetCompletedValue()>=banks_[k].lastRead){b=k;break;}
        }
        if(b<0)return;""")
    s=one(s,"const std::filesystem::path& dir,UINT,bool confidenceEnabled=false){",
          "const std::filesystem::path& dir,UINT,bool confidenceEnabled=false,bool temporalEnabled=false){")
    s=one(s,"confidenceEnabled_=confidenceEnabled;","confidenceEnabled_=confidenceEnabled;temporalEnabled_=temporalEnabled;")
    s=one(s,"D3D12_ROOT_PARAMETER p[3]{};","D3D12_ROOT_PARAMETER p[4]{};")
    s=one(s,"p[0].Constants.Num32BitValues=prep?4:12;","p[0].Constants.Num32BitValues=prep?4:16;")
    s=one(s,"D3D12_ROOT_SIGNATURE_DESC desc{};desc.NumParameters=3;desc.pParameters=p;",
          """p[3].ParameterType=D3D12_ROOT_PARAMETER_TYPE_SRV;p[3].Descriptor.ShaderRegister=1;
        D3D12_ROOT_SIGNATURE_DESC desc{};desc.NumParameters=prep?3:4;desc.pParameters=p;""")
    s=one(s,"ByteAddressBuffer metric:register(t0);","ByteAddressBuffer metric:register(t0);\nByteAddressBuffer previousMetric:register(t1);")
    s=one(s,"float tx,ty,oldYaw,oldPitch,newYaw,newPitch,maxJump,pad;};",
          "float tx,ty,oldYaw,oldPitch,newYaw,newPitch,maxJump,pad;float priorYaw,priorPitch,priorValid,priorWeight;};")
    s=one(s,"float Z(int2 q){q=clamp(q,0,int2(ow-1,oh-1));return asfloat(metric.Load(4*(q.y*ow+q.x)));}",
          """float Z(int2 q){q=clamp(q,0,int2(ow-1,oh-1));return asfloat(metric.Load(4*(q.y*ow+q.x)));}
float PZ(int2 q){q=clamp(q,0,int2(ow-1,oh-1));return asfloat(previousMetric.Load(4*(q.y*ow+q.x)));}""")
    s=one(s," m=clamp(m/old.z,.1,1000.);",r""" m=clamp(m/old.z,.1,1000.);
 // Independently align the older completed map to the current view.
 // Only compare pixels with a coherent older depth neighborhood.
 if(priorValid>.5){
    float3 pr=ToView(ToWorld(ray,newYaw,newPitch),priorYaw,priorPitch);
    if(pr.z>.01){
       float2 pu=float2(.5+.5*pr.x/(pr.z*tx),.5-.5*pr.y/(pr.z*ty));
       if(all(pu>0.)&&all(pu<1.)){
          int2 pq=int2(round(pu*float2(ow,oh)-.5));
          float d=PZ(pq);
          float4 dn=float4(PZ(pq+int2(1,0)),PZ(pq-int2(1,0)),PZ(pq+int2(0,1)),PZ(pq-int2(0,1)));
          if(isfinite(d)&&d>0&&all(isfinite(dn))&&all(dn>0)&&all(abs(dn-d)<=max(.2,d*.20))){
             float aligned=clamp(d/pr.z,.1,1000.);
             // Reject a surface inconsistent with independent history;
             // validity stays zero and the flow proxy is retained.
             if(abs(aligned-m)>max(.20,m*.25))return;
             m=lerp(m,aligned,priorWeight);
          }
       }
    }
 }""")
    s=one(s,"const int i=published_.load(std::memory_order_acquire);if(i<0)return false;",
          "const int pair=published_.load(std::memory_order_acquire);\n        const int i=Current(pair);if(i<0)return false;")
    s=one(s,"Transition(l,b.data.Get(),ua,ns);Transition(l,depth,ns,ua);Transition(l,validity_.Get(),ns,ua);",
          """int pi=Previous(pair);
        if(!temporalEnabled_||pi<0||banks_[pi].epoch!=b.epoch||
           banks_[pi].stamp>=b.stamp||stamp-banks_[pi].stamp>freq_*100/1000||
           std::abs(std::remainder(double(yaw-banks_[pi].yaw),6.283185307179586))+
           std::abs(pitch-banks_[pi].pitch)>.08)pi=-1;
        auto& prior=banks_[pi>=0?pi:i];
        Transition(l,b.data.Get(),ua,ns);
        if(pi>=0)Transition(l,prior.data.Get(),ua,ns);
        Transition(l,depth,ns,ua);Transition(l,validity_.Get(),ns,ua);""")
    s=one(s,"struct C{UINT dw,dh,ow,oh;float tx,ty,oy,op,ny,np,jump,pad;} c{dw_,dh_,ow_,oh_,tx,ty,b.yaw,b.pitch,yaw,pitch,.25f,confidenceEnabled_?1.f:0.f};",
          """const float age=pi>=0?float(stamp-prior.stamp)/float(freq_):0.f;
        const float weight=pi>=0?.25f*std::clamp(1.f-age/.1f,0.f,1.f):0.f;
        struct C{UINT dw,dh,ow,oh;float tx,ty,oy,op,ny,np,jump,pad,py,pp,valid,weight;} c{
            dw_,dh_,ow_,oh_,tx,ty,b.yaw,b.pitch,yaw,pitch,.25f,confidenceEnabled_?1.f:0.f,
            prior.yaw,prior.pitch,pi>=0?1.f:0.f,weight};""")
    s=one(s,"l->SetComputeRoot32BitConstants(0,12,&c,0);l->SetComputeRootDescriptorTable(1,Gpu(1));l->SetComputeRootShaderResourceView(2,b.data->GetGPUVirtualAddress());",
          """l->SetComputeRoot32BitConstants(0,16,&c,0);l->SetComputeRootDescriptorTable(1,Gpu(1));l->SetComputeRootShaderResourceView(2,b.data->GetGPUVirtualAddress());
        l->SetComputeRootShaderResourceView(3,prior.data->GetGPUVirtualAddress());""")
    s=one(s,"Transition(l,validity_.Get(),ua,ns);Transition(l,depth,ua,ns);Transition(l,b.data.Get(),ns,ua);b.lastRead=done;++accepted_;",
          """Transition(l,validity_.Get(),ua,ns);Transition(l,depth,ua,ns);Transition(l,b.data.Get(),ns,ua);b.lastRead=done;++accepted_;
        if(pi>=0){Transition(l,prior.data.Get(),ns,ua);prior.lastRead=done;}""")
    return s
edit(root/"jf_ai_depth.h",depth)
h=(root/"jf_ai_depth.h").read_text(encoding="utf-8")
for name,body in re.findall(r'char (prepShader|postShader)\[\]=R"HLSL\((.*?)\)HLSL";',h,re.S):
    (assets/("v6-"+name+".hlsl")).write_text(body,encoding="utf-8")
edit(root/"v130_protected_warp.h",lambda s:one(s,
    "aiDepth_.Init(dev,w_,h_,native_.Depth(),directory,Ring,jf::protectionMode==3);",
    "aiDepth_.Init(dev,w_,h_,native_.Depth(),directory,Ring,jf::protectionMode==3,jf::temporalGeometry);"))

# Reuse existing backward flow to follow confidently protected foreground
# pixels over small animation steps. Require previous protected footprint
# and color agreement; never grow new confidence on motion alone.
def fused(s):
    return one(s,"    uint quantized=(uint)round(saturate(score)*255.);",r"""    if((priorHudValid&9u)==9u&&score<.65&&local>1.5&&speed>.5&&speed<=min(3.,.30*local)&&edge>.035){
        float2 oldPos=float2(p)+v;
        if(all(oldPos>=0.)&&all(oldPos<=float2(last))){
            int2 op=int2(round(oldPos));
            float oldConfidence=previousHud.Load(int3(op,0));
            if(oldConfidence>=.85){
                float3 curColor=curRGB.Load(int3(p,0)).rgb;
                float3 oldColor=prevRGB.Load(int3(op,0)).rgb;
                float3 delta=abs(curColor-oldColor);
                if(max(delta.x,max(delta.y,delta.z))<=.035)
                    score=max(score,oldConfidence-.08);
            }
        }
    }
    uint quantized=(uint)round(saturate(score)*255.);""")
edit(assets/"expand-protect-fused.hlsl",fused)
def extrap(s):
    a=s.index('R"CONVERT(')+len('R"CONVERT(');b=s.index(')CONVERT";',a)
    s=s[:a]+fused(s[a:b])+s[b:]
    return one(s,"(jf::protectionMode>=2?4u:0u)};",
          "(jf::protectionMode>=2?4u:0u)|(jf::temporalGeometry&&jf::protectionMode==3?8u:0u)};")
edit(root/"v117_extrapolation.h",extrap)
print("V12 fenced three-bank AI depth history, two independently aligned completed maps, conservative disagreement rejection, bounded foreground confidence tracking; V11 selectable.")
