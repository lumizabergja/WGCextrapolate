from pathlib import Path
root=Path("fg/source")
def sub(s,a,b):
    assert s.count(a)==1, f"D2E anchor mismatch ({s.count(a)}): {a[:150]}"
    return s.replace(a,b,1)
# Start from the original descriptor/fence adapter, not the V3 recurrent architecture.
s=Path("mouse-semantic-v1.h").read_text(encoding="utf-8")
s=sub(s,"Stages=12, TableSize=11, FloatCount=27520","Stages=9, TableSize=11, FloatCount=26020")
a=s.index("    static constexpr Layer Layers[Stages]=")
b=s.index("    struct Constants",a)
s=s[:a]+'''    static constexpr Layer Layers[Stages]={
        {0,12,1,1,0,0,0,0,-1,false},
        {12,24,3,1,0,2592,1,1,0,false},
        {24,24,3,1,2616,7800,1,1,1,false},
        {3,32,1,1,7824,7920,1,2,-1,false},
        {32,48,1,1,7952,9488,0,2,3,false},
        {24,32,3,1,9536,16448,1,3,2,false},
        {32,24,3,2,16480,23392,1,1,5,false},
        {24,12,3,1,23416,26008,0,1,6,false},
        {0,1,1,1,0,0,0,4,7,true}};
'''+s[b:]
shader=r"""
Texture2D<float4> prevFrame:register(t0);
Texture2D<float4> curFrame:register(t1);
Texture2D<float2> unusedFlow:register(t2);
StructuredBuffer<float> inputFeature:register(t3);
StructuredBuffer<float> mods:register(t4);
StructuredBuffer<float> weights:register(t5);
RWStructuredBuffer<float> outputFeature:register(u0);
RWTexture2D<float4> outputImage:register(u1);
SamplerState bilinear:register(s0);
cbuffer Settings:register(b0){
 uint aw,ah,cw,ch; uint dw,dh,cin,cout; uint kernel,dilation,woff,boff;
 uint op,sw,sh,activation;
 float ox,oy,mx,my,horizon,center,outputW,outputH;
};
uint idx(uint x,uint y,uint c){return (c*ch+y)*cw+x;}
float silu(float x){return x/(1+exp(-clamp(x,-80.,80.)));}
float shuffled(int2 p,uint c){
 p=clamp(p,int2(0,0),int2(aw-1,ah-1));
 uint k=c*4+(uint(p.y)%2)*2+(uint(p.x)%2);
 return inputFeature[idx(uint(p.x)/2,uint(p.y)/2,k)];
}
float residual(float2 uv,uint c){
 float2 q=uv*float2(aw,ah)-.5;
 int2 p=int2(floor(q));float2 f=frac(q);
 return lerp(lerp(shuffled(p,c),shuffled(p+int2(1,0),c),f.x),
             lerp(shuffled(p+int2(0,1),c),shuffled(p+int2(1,1),c),f.x),f.y);
}
[numthreads(8,8,1)]
void CSMain(uint3 id:SV_DispatchThreadID){
 if(id.x>=dw||id.y>=dh||id.z>=cout)return;
 uint c=id.z;
 if(op==4){
   float2 uv=(float2(id.xy)+.5)/float2(sw,sh);
   // Native output: retain anchor detail and add the learned low-resolution RGB residual.
   // This is not a native-resolution neural model and does not move high-frequency detail.
   float3 src=curFrame.Load(int3(id.xy,0)).rgb;
   float3 r=float3(residual(uv,0),residual(uv,1),residual(uv,2));
   outputImage[id.xy]=float4(saturate(src+r),1);return;
 }
 float v=0;
 if(op==0){
   uint2 p=id.xy*2+uint2(c%2,(c/2)%2);
   v=curFrame.SampleLevel(bilinear,(float2(p)+.5)/float2(aw,ah),0)[c/4];
 }else if(op==2){
   v=weights[boff+c];
   [loop]for(uint j=0;j<cin;j++){
      float x=0;
      if(cin==3)x=(j==0?mx:(j==1?my:horizon));
      else x=inputFeature[j];
      v+=weights[woff+c*cin+j]*x;
   }
 }else{
   v=weights[boff+c];
   [loop]for(uint j=0;j<cin;j++)
   [unroll]for(int ky=0;ky<3;ky++)
   [unroll]for(int kx=0;kx<3;kx++){
       int2 p=int2(id.xy)+(int2(kx,ky)-1)*int(dilation);
       if(any(p<0)||any(p>=int2(cw,ch)))continue;
       float x=inputFeature[idx(p.x,p.y,j)];
       if(op==3)x=x*(1+mods[j])+mods[j+24];
       v+=x*weights[woff+((c*cin+j)*3+ky)*3+kx];
   }
 }
 if(activation==1)v=silu(v);
 outputFeature[op==2?c:idx(id.x,id.y,c)]=v;
}
"""
Path("d2e-native-presenter.hlsl").write_text(shader,encoding="utf-8")
s=sub(s,"// SHADER_PLACEHOLDER",shader)
s=sub(s,"const UINT dw=render?sw_:(l.detail?aw_:cw_),dh=render?sh_:(l.detail?ah_:ch_);",
    "const UINT dw=render?sw_:(l.op==2?1:cw_),dh=render?sh_:(l.op==2?1:ch_);")
s=sub(s,"bool Enabled() const{return enabled_;}","bool Enabled() const{return enabled_;}\n    void Cancel(){pending_=false;}")
a=s.index("        // Low-resolution semantic test;")
b=s.index("        wchar_t exe[",a)
s=s[:a]+"        aw_=96;ah_=64;cw_=48;ch_=32;\n"+s[b:]
s=s.replace("semantic-weights.bin","d2e-native-weights.bin")
s=sub(s,"weights_=jf::Buf(dev,FloatCount*4,D3D12_HEAP_TYPE_UPLOAD,D3D12_RESOURCE_STATE_GENERIC_READ);",
    """auto upload=jf::Buf(dev,FloatCount*4,D3D12_HEAP_TYPE_UPLOAD,D3D12_RESOURCE_STATE_GENERIC_READ);
        weights_=jf::Buf(dev,FloatCount*4,D3D12_HEAP_TYPE_DEFAULT,D3D12_RESOURCE_STATE_COPY_DEST);""")
s=sub(s,'HR(weights_->Map(0,&empty,&ptr),"MouseSemantic weights map");','HR(upload->Map(0,&empty,&ptr),"D2E weights map");')
s=sub(s,"std::memcpy(ptr,data.data(),FloatCount*4);weights_->Unmap(0,nullptr);",
    """std::memcpy(ptr,data.data(),FloatCount*4);upload->Unmap(0,nullptr);
        {
            D3D12_COMMAND_QUEUE_DESC qd{};qd.Type=D3D12_COMMAND_LIST_TYPE_DIRECT;
            ComPtr<ID3D12CommandQueue> q;HR(dev->CreateCommandQueue(&qd,IID_PPV_ARGS(&q)),"D2E upload queue");
            ComPtr<ID3D12CommandAllocator> alloc;HR(dev->CreateCommandAllocator(D3D12_COMMAND_LIST_TYPE_DIRECT,IID_PPV_ARGS(&alloc)),"D2E upload allocator");
            ComPtr<ID3D12GraphicsCommandList> list;HR(dev->CreateCommandList(0,D3D12_COMMAND_LIST_TYPE_DIRECT,alloc.Get(),nullptr,IID_PPV_ARGS(&list)),"D2E upload list");
            list->CopyBufferRegion(weights_.Get(),0,upload.Get(),0,FloatCount*4);
            Barrier(list.Get(),weights_.Get(),D3D12_RESOURCE_STATE_COPY_DEST,FeatureRead);
            HR(list->Close(),"D2E upload close");ID3D12CommandList* ls[]={list.Get()};q->ExecuteCommandLists(1,ls);
            ComPtr<ID3D12Fence> fence;HR(dev->CreateFence(0,D3D12_FENCE_FLAG_NONE,IID_PPV_ARGS(&fence)),"D2E upload fence");
            HR(q->Signal(fence.Get(),1),"D2E upload signal");
            HANDLE e=CreateEventW(nullptr,FALSE,FALSE,nullptr);if(!e)throw std::runtime_error("D2E upload event");
            HRESULT h=fence->SetEventOnCompletion(1,e);if(FAILED(h)){CloseHandle(e);HR(h,"D2E upload wait");}
            DWORD w=WaitForSingleObject(e,INFINITE);CloseHandle(e);if(w!=WAIT_OBJECT_0)throw std::runtime_error("D2E upload failed");
        }""")
s=sub(s,"count_[j]=(l.detail?aw_*ah_:cw_*ch_)*l.co;","count_[j]=(l.op==2?1:cw_*ch_)*l.co;")
s=sub(s,"StructuredSrv(dev,(j==7||render)?feature_[5].Get():nullptr,count_[5],hnd);",
    "StructuredSrv(dev,j==5?feature_[4].Get():nullptr,j==5?count_[4]:1,hnd);")
s=sub(s,"StructuredSrv(dev,render?feature_[6].Get():nullptr,count_[6],hnd);","StructuredSrv(dev,nullptr,1,hnd);")
s=sub(s,"StructuredSrv(dev,render?feature_[10].Get():nullptr,count_[10],hnd);","StructuredSrv(dev,nullptr,1,hnd);")
s=sub(s,"for(UINT j=0;j<Stages-1;++j)Dispatch(list,color,j,0,0,0,0,0,center,outW,outH);",
    "for(UINT j=0;j<3;++j)Dispatch(list,color,j,0,0,0,0,0,center,outW,outH);")
s=sub(s,"Dispatch(list,color,Stages-1,ox,oy,mx,my,horizon,center,outW,outH);",
    "for(UINT j=3;j<Stages;++j)Dispatch(list,color,j,ox,oy,mx,my,horizon,center,outW,outH);")
(root/"mouse-semantic-v1.h").write_text(s,encoding="utf-8")
p=root/"main.cpp";s=p.read_text(encoding="utf-8")
# Match the original D2E training action convention, not V3's screen displacement.
# 1.5 sensitivity / 90 horizontal FOV assumptions are the same as training.
a=s.index("                // V129: launch one prediction")
b=s.index("                // Anchor pacing to the actual Present call",a)
q=s[a:b]
q=sub(q,"if(continuousAction){mouseYaw=sx;mousePitch=sy;}",
    """if(continuousAction){
                                const auto raw=gLateMouse.Since(latestTime);
                                constexpr float radPerCount=.033f*.01745329252f;
                                mouseYaw=std::clamp(tanf(std::clamp(float(raw.first)*radPerCount,-.5f,.5f))*12.f,-1.f,1.f);
                                mousePitch=std::clamp(tanf(std::clamp(float(raw.second)*radPerCount,-.5f,.5f))*8.f,-1.f,1.f);
                            }""")
# A one-frame time horizon is in units of 20 milliseconds, matching training.
q=sub(q,"if(continuousAction)alpha=std::max(0.f,float(elapsed)/float(delta));",
    "if(continuousAction)alpha=std::clamp(float(elapsed)/float(freq)*50.f,0.f,1.25f);")
s=s[:a]+q+s[b:]
p.write_text(s,encoding="utf-8")
print("D2E native presenter: exact learned convolution/MLP weights, cached encoder, native residual output. Legacy NVOFA admission retained; no flow input to decoder.")
