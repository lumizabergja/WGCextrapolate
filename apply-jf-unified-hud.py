"""Integrate trained HUD/crosshair/cursor head in native D3D12 protection pass.
Uses five completed real RGB anchors, selected profile, and original shader
protection as conservative union. No CPU image transfers. Not TensorRT."""
from pathlib import Path
import torch,numpy as np
root=Path("fg/source");assets=Path("fg/justflow-original")
m=torch.load("unified-model/unified.pt",map_location="cpu",weights_only=True)
def sub(s,a,b):
    assert s.count(a)==1,"unified HUD anchor mismatch: "+a[:150]
    return s.replace(a,b,1)
# One packed constant buffer per profile. Each layer weight/bias contiguous.
banks=[]
for i in range(3):
    a=[]
    for j in range(3):
        a.extend(m[f"protection.weights.{j}"][i].numpy().ravel().tolist())
        a.extend(m[f"protection.biases.{j}"][i].numpy().ravel().tolist())
    a.append(float(m["threshold"][i]));assert len(a)==1540 and np.isfinite(a).all()
    banks.append(a)
# Actual GPU weights, not a separately-trained shader heuristic.
def fmt(v):
    s=format(v,".9g");return s+(".0" if "." not in s and "e" not in s else "")+"f"
header="#pragma once\nnamespace jf {\ninline constexpr float HudBank[3][1540]={\n"+",\n".join("{"+",".join(map(fmt,a))+"}" for a in banks)+"\n};\n}\n"
(root/"jf_trained_hud_weights.h").write_text(header,encoding="utf-8")
shader=r'''
Texture2D<float4> rgbNow:register(t4);
Texture2D<uint4> rgbPrevious:register(t5);
Buffer<float> neuralWeights:register(t6);
RWTexture2D<uint4> rgbHistoryOut:register(u3);
uint PackRgb(float3 rgb){
 uint3 c=(uint3)round(saturate(rgb)*255.0);
 return c.r|(c.g<<8)|(c.b<<16);
}
float3 UnpackBgr(uint p){return float3((p>>16)&255,(p>>8)&255,p&255)/255.;}
int2 ClampPixel(int2 p){return clamp(p,int2(0,0),int2(w-1,h-1));}
float3 CurrentBgr(int2 p){return rgbNow.Load(int3(ClampPixel(p),0)).bgr;}
float Luma(float3 bgr){return dot(bgr,float3(.114,.587,.299));}
float CurrentLum(int2 p){return Luma(CurrentBgr(p));}
float3 TemporalSpread(int2 p){
 p=ClampPixel(p);uint4 hst=rgbPrevious.Load(int3(p,0));float3 c=CurrentBgr(p);
 float3 a=UnpackBgr(hst.x),b=UnpackBgr(hst.y),c1=UnpackBgr(hst.z),d=UnpackBgr(hst.w);
 return max(c,max(max(a,b),max(c1,d)))-min(c,min(min(a,b),min(c1,d)));
}
float StableAt(int2 p){float3 a=TemporalSpread(p);return max(a.x,max(a.y,a.z));}
float BlurStable(int2 p,int r){
 float s=0;[loop]for(int y=-r;y<=r;++y)[loop]for(int x=-r;x<=r;++x)s+=StableAt(p+int2(x,y));
 return s/float((2*r+1)*(2*r+1));
}
float BlurLum(int2 p,int r){
 float s=0;[loop]for(int y=-r;y<=r;++y)[loop]for(int x=-r;x<=r;++x)s+=CurrentLum(p+int2(x,y));
 return s/float((2*r+1)*(2*r+1));
}
float Contrast(int2 p){
 float c=CurrentLum(p);return max(abs(c-BlurLum(p,1)),abs(c-BlurLum(p,3)));
}
float Edge(int2 p){
 float hi=0,lo=1;[unroll]for(int y=-1;y<=1;++y)[unroll]for(int x=-1;x<=1;++x){float a=CurrentLum(p+int2(x,y));hi=max(hi,a);lo=min(lo,a);}
 return hi-lo;
}
float Silu(float x){return x/(1+exp(-clamp(x,-80.,80.)));}
float NeuralHud(int2 p,uint4 old,uint age){
 if(age<4||aiProfile<0)return 0;
 // Conservative candidate screen; restrict expensive neighborhood features
 // to low temporal variation with local contrast. This changes recall and
 // is not the offline benchmark. Native pixels never rescaled.
 float3 cur=CurrentBgr(p),a=UnpackBgr(old.x),b=UnpackBgr(old.y),c=UnpackBgr(old.z),d=UnpackBgr(old.w);
 float3 spread=max(cur,max(max(a,b),max(c,d)))-min(cur,min(min(a,b),min(c,d)));
 float stable=max(spread.x,max(spread.y,spread.z));
 if(stable>.40)return 0;
 float edge=Edge(p);if(edge<.025)return 0;
 float f[20];
 f[0]=cur.x;f[1]=cur.y;f[2]=cur.z;f[3]=spread.x;f[4]=spread.y;f[5]=spread.z;
 f[6]=dot(abs(cur-a)+abs(a-b)+abs(b-c)+abs(c-d),float3(1./12.,1./12.,1./12.));
 f[7]=stable;f[8]=Contrast(p);f[9]=BlurStable(p,4);f[10]=edge;f[11]=abs(f[9]-stable);
 // The research model's spatial features were patch-relative. Runtime
 // uses screen-relative position; real-frame validation is required.
 f[12]=abs((float(p.x)+.5)/w*2-1);f[13]=abs((float(p.y)+.5)/h*2-1);
 f[14]=BlurStable(p,1);f[15]=BlurStable(p,2);
 f[16]=abs(f[14]-stable);f[17]=abs(f[15]-stable);
 float e=0,k=0;
 [loop]for(int y=-2;y<=2;++y)[loop]for(int x=-2;x<=2;++x){int2 q=p+int2(x,y);e+=Edge(q);k+=Contrast(q);}
 f[18]=e/25.;f[19]=k/25.;
 float l0[32],l1[24],l2[3];
 [loop]for(int j=0;j<32;++j){float v=neuralWeights[640+j];[loop]for(int i=0;i<20;++i)v+=f[i]*neuralWeights[j*20+i];l0[j]=Silu(v);}
 [loop]for(int j=0;j<24;++j){float v=neuralWeights[1440+j];[loop]for(int i=0;i<32;++i)v+=l0[i]*neuralWeights[672+j*32+i];l1[j]=Silu(v);}
 [unroll]for(int j=0;j<3;++j){float v=neuralWeights[1536+j];[loop]for(int i=0;i<24;++i)v+=l1[i]*neuralWeights[1464+j*24+i];l2[j]=v;}
 float q=max(l2[0],max(l2[1],l2[2]));
 float3 prob=exp(float3(l2[0],l2[1],l2[2])-q);prob/=prob.x+prob.y+prob.z;
 return max(prob.y,prob.z)>=max(.5,neuralWeights[1539])?1.:0.;
}
'''
# Integrate into actual native D3D12 flow conversion, on the same ordered
# history queue, with ping-pong color history and immutable descriptors.
def patch_shader(s):
    s=sub(s,"uint fw,fh,gw,gh,w,h,priorHudValid;","uint fw,fh,gw,gh,w,h,priorHudValid;int aiProfile;")
    s=sub(s,"[numthreads(16,8,1)]",shader+"\n[numthreads(16,8,1)]")
    s=sub(s," const float confidence=HudConfidence(int2(id.xy));\n hudOut[id.xy]=confidence;\n weightOut[id.xy]=max(StaticWeight(uv,v/float2(w,h)),smoothstep(.65,.95,confidence));",r''' const int2 pos=int2(id.xy);
 uint4 old=uint4(0,0,0,0);uint age=0;
 if(priorHudValid!=0){old=rgbPrevious.Load(int3(pos,0));age=min(4u,old.x>>24);}
 uint nextAge=min(4u,age+1);
 rgbHistoryOut[id.xy]=uint4(PackRgb(rgbNow.Load(int3(pos,0)).rgb)|(nextAge<<24),old.x&0xffffff,old.y,old.z);
 float learned=NeuralHud(pos,old,age);
 const float confidence=max(HudConfidence(pos),learned);
 hudOut[id.xy]=confidence;
 weightOut[id.xy]=max(StaticWeight(uv,v/float2(w,h)),smoothstep(.65,.95,confidence));''')
    return s
p=assets/"expand-protect-fused.hlsl";fused=patch_shader(p.read_text(encoding="utf-8"));p.write_text(fused,encoding="utf-8")
p=root/"v117_extrapolation.h";s=p.read_text(encoding="utf-8")
s='#include "jf_trained_motion.h"\n#include "jf_trained_hud_weights.h"\n'+s
a=s.index('R"CONVERT(')+len('R"CONVERT(');b=s.index(')CONVERT";',a);s=s[:a]+fused+s[b:]
s=sub(s,"hd.NumDescriptors=NvofBridge::kFlowSlots*2*7;","hd.NumDescriptors=NvofBridge::kFlowSlots*2*11;")
s=sub(s,"cr[0].NumDescriptors=4;","cr[0].NumDescriptors=7;")
s=sub(s,"cr[1].NumDescriptors=3;cr[1].OffsetInDescriptorsFromTableStart=4;","cr[1].NumDescriptors=4;cr[1].OffsetInDescriptorsFromTableStart=7;")
s=sub(s,"cp[1].Constants.Num32BitValues=7;","cp[1].Constants.Num32BitValues=8;")
s=sub(s,"computed_,weight_[2],hud_[2];","computed_,weight_[2],hud_[2],rgbHistory_[2],hudWeights_;")
s=sub(s,"        rectBuffer_=jf::Buf(dev,1024,D3D12_HEAP_TYPE_UPLOAD,D3D12_RESOURCE_STATE_GENERIC_READ);",'''        for(UINT i=0;i<2;++i)rgbHistory_[i]=jf::Tex(dev,w_,h_,DXGI_FORMAT_R32G32B32A32_UINT);
        hudWeights_=jf::Buf(dev,sizeof(jf::HudBank[0]),D3D12_HEAP_TYPE_UPLOAD,D3D12_RESOURCE_STATE_GENERIC_READ);
        {void* p=nullptr;D3D12_RANGE none{0,0};HR(hudWeights_->Map(0,&none,&p),"AI HUD weights map");memcpy(p,jf::HudBank[std::clamp(jf::trainedProfile,0,2)],sizeof(jf::HudBank[0]));hudWeights_->Unmap(0,nullptr);}
        rectBuffer_=jf::Buf(dev,1024,D3D12_HEAP_TYPE_UPLOAD,D3D12_RESOURCE_STATE_GENERIC_READ);''')
s=sub(s,"const UINT offset=(slot*2+index)*7;","const UINT offset=(slot*2+index)*11;")
s=sub(s,"jf::Srv(dev,hud_[1-index].Get(),cpu);cpu.ptr+=stride_;",'''jf::Srv(dev,hud_[1-index].Get(),cpu);cpu.ptr+=stride_;
        jf::Srv(dev,color_[index].Get(),cpu);cpu.ptr+=stride_;
        jf::Srv(dev,rgbHistory_[1-index].Get(),cpu);cpu.ptr+=stride_;
        D3D12_SHADER_RESOURCE_VIEW_DESC hw{};hw.Format=DXGI_FORMAT_R32_FLOAT;hw.ViewDimension=D3D12_SRV_DIMENSION_BUFFER;hw.Shader4ComponentMapping=D3D12_DEFAULT_SHADER_4_COMPONENT_MAPPING;hw.Buffer.NumElements=1540;dev->CreateShaderResourceView(hudWeights_.Get(),&hw,cpu);cpu.ptr+=stride_;''')
s=sub(s,"jf::Uav(dev,hud_[index].Get(),cpu);",'''jf::Uav(dev,hud_[index].Get(),cpu);cpu.ptr+=stride_;
        jf::Uav(dev,rgbHistory_[index].Get(),cpu);
        jf::Barrier(list,rgbHistory_[index].Get(),jf::Read,D3D12_RESOURCE_STATE_UNORDERED_ACCESS);''')
s=sub(s,"const UINT extent[]={flowW_,flowH_,jf::GrayW(w_),jf::GrayH(h_),w_,h_,priorHudValid?1u:0u};","const UINT extent[]={flowW_,flowH_,jf::GrayW(w_),jf::GrayH(h_),w_,h_,priorHudValid?1u:0u,UINT(jf::trainedProfile)};")
s=sub(s,"list->SetComputeRoot32BitConstants(1,7,extent,0);","list->SetComputeRoot32BitConstants(1,8,extent,0);")
s=sub(s,"jf::Barrier(list,hud_[index].Get(),D3D12_RESOURCE_STATE_UNORDERED_ACCESS,jf::Read);","jf::Barrier(list,hud_[index].Get(),D3D12_RESOURCE_STATE_UNORDERED_ACCESS,jf::Read);\n        jf::Barrier(list,rgbHistory_[index].Get(),D3D12_RESOURCE_STATE_UNORDERED_ACCESS,jf::Read);")
p.write_text(s,encoding="utf-8")
print("All three trained HUD/reticle experts integrated into the actual native protection pass; five real RGB frames, D3D12 GPU shader, experimental candidate gating.")
