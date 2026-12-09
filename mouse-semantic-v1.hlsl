// MouseSemantic V1: original trained PyTorch encoder, translated to GPU compute.
// Weight layout is OIHW then bias, float32. No CPU image transfer.
Texture2D<float4> prevFrame:register(t0);
Texture2D<float4> curFrame:register(t1);
Texture2D<float2> motionField:register(t2);
StructuredBuffer<float> inputFeature:register(t3);
StructuredBuffer<float> coarseMask:register(t4);
StructuredBuffer<float> weights:register(t5);
StructuredBuffer<float> correction:register(t6);
StructuredBuffer<float> detailMask:register(t7);
Texture2D<float> staticWeight:register(t8);
RWStructuredBuffer<float> outputFeature:register(u0);
RWTexture2D<float4> outputImage:register(u1);
SamplerState bilinear:register(s0);
cbuffer Settings:register(b0){
 uint aw,ah,cw,ch;
 uint dw,dh,cin,cout;
 uint kernel,dilation,woff,boff;
 uint op,sw,sh,activation;
 float4 camera; // historical forward displacement xy, commanded forward displacement zw
 float horizon,center,outputW,outputH;
};
uint Index(uint x,uint y,uint c,uint w,uint h){return (c*h+y)*w+x;}
float BufferSample(StructuredBuffer<float> b,float2 uv,uint c,uint w,uint h){
 float2 q=uv*float2(w,h)-.5;
 int2 p=int2(floor(q));float2 f=frac(q);
 int2 lo=clamp(p,0,int2(w-1,h-1)),hi=clamp(p+1,0,int2(w-1,h-1));
 return lerp(lerp(b[Index(lo.x,lo.y,c,w,h)],b[Index(hi.x,lo.y,c,w,h)],f.x),
             lerp(b[Index(lo.x,hi.y,c,w,h)],b[Index(hi.x,hi.y,c,w,h)],f.x),f.y);
}
float3 Prob(float2 uv){
 float logit[5];float maxLogit=-1e20;
 [unroll]for(uint c=0;c<5;++c){
  logit[c]=BufferSample(coarseMask,uv,c,cw,ch)+BufferSample(detailMask,uv,c,aw,ah);
  maxLogit=max(maxLogit,logit[c]);
 }
 float z=0;[unroll]for(uint j=0;j<5;++j){logit[j]=exp(logit[j]-maxLogit);z+=logit[j];}
 return float3(logit[0],logit[1]+logit[2],logit[3]+logit[4])/max(z,1e-8);
}
[numthreads(8,8,1)]
void CSMain(uint3 id:SV_DispatchThreadID){
 if(id.x>=dw||id.y>=dh||id.z>=cout)return;
 float2 uv=(float2(id.xy)+.5)/float2(dw,dh);
 if(op==0){
  float value;
  if(id.z<3)value=prevFrame.SampleLevel(bilinear,uv,0)[id.z];
  else if(id.z<6)value=curFrame.SampleLevel(bilinear,uv,0)[id.z-3];
  else value=motionField.SampleLevel(bilinear,uv,0)[id.z-6]/float2(sw,sh)[id.z-6]*10;
  outputFeature[Index(id.x,id.y,id.z,dw,dh)]=value;return;
 }
 if(op==1){
  float value=weights[boff+id.z];int r=int(kernel/2);
  [loop]for(uint c=0;c<cin;++c)
   [loop]for(uint ky=0;ky<kernel;++ky)
    [loop]for(uint kx=0;kx<kernel;++kx){
     int2 p=int2(id.xy)+(int2(kx,ky)-r)*int(dilation);
     if(all(p>=0)&&all(p<int2(dw,dh))){
      uint wi=woff+((id.z*cin+c)*kernel+ky)*kernel+kx;
      value+=inputFeature[Index(p.x,p.y,c,dw,dh)]*weights[wi];
     }
    }
  if(activation==1)value=value/(1+exp(-clamp(value,-80.,80.)));
  if(activation==2)value=2*(2/(1+exp(-clamp(2*value,-80.,80.)))-1);
  outputFeature[Index(id.x,id.y,id.z,dw,dh)]=value;return;
 }
 if(op==2){
  float value=0;
  if(id.z<3)value=curFrame.SampleLevel(bilinear,uv,0)[id.z];
  else if(id.z<8){
   float a[5];float mx=-1e20;
   [unroll]for(uint c=0;c<5;++c){a[c]=BufferSample(coarseMask,uv,c,cw,ch);mx=max(mx,a[c]);}
   float sum=0;[unroll]for(uint k=0;k<5;++k){a[k]=exp(a[k]-mx);sum+=a[k];}
   value=a[id.z-3]/max(sum,1e-8);
  }else if(id.z==8)value=2*float(id.x)/max(1u,dw-1)-1;
  else value=2*float(id.y)/max(1u,dh-1)-1;
  outputFeature[Index(id.x,id.y,id.z,dw,dh)]=value;return;
 }
 // Native-resolution single reconstruction pass. No second mouse warp.
 float4 current=curFrame.Load(int3(id.xy,0));
 if(center>0&&length((uv-.5)*float2(outputW,outputH))<=center){outputImage[id.xy]=current;return;}
 float2 nativeExtent=float2(sw,sh);
 float2 f=motionField.SampleLevel(bilinear,uv,0)+
   float2(BufferSample(correction,uv,0,cw,ch),BufferSample(correction,uv,1,cw,ch))*nativeExtent/float2(aw,ah);
 float3 mask=Prob(uv);
 float staticAlpha=mask.z>.9?1:mask.z;
 // Existing native temporal confidence also protects fine HUD edges.
 staticAlpha=max(staticAlpha,smoothstep(.85,.98,staticWeight.Load(int3(id.xy,0))));
 float2 worldUV=uv+((f+camera.xy)*horizon-camera.zw)/nativeExtent;
 float2 weaponUV=uv+f*horizon/nativeExtent;
 float3 world=curFrame.SampleLevel(bilinear,worldUV,0).rgb;
 float worldAlpha=Prob(worldUV).x;
 float3 old=prevFrame.SampleLevel(bilinear,worldUV+f/nativeExtent,0).rgb;
 world=lerp(old,world,worldAlpha);
 float3 weapon=curFrame.SampleLevel(bilinear,weaponUV,0).rgb;
 float foregroundAlpha=Prob(weaponUV).y*(1-staticAlpha);
 outputImage[id.xy]=float4(saturate(lerp(lerp(world,weapon,foregroundAlpha),current.rgb,staticAlpha)),1);
}
