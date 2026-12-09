// V3 recurrent action-conditioned learned convolution. No camera matrix or warp.
Texture2D<float4> prevFrame:register(t0);
Texture2D<float4> curFrame:register(t1);
Texture2D<float2> motionField:register(t2);
StructuredBuffer<float> inputFeature:register(t3);
StructuredBuffer<float> anchor:register(t4);
StructuredBuffer<float> weights:register(t5);
StructuredBuffer<float> hidden:register(t6);
StructuredBuffer<float> gates:register(t7);
Texture2D<float> staticWeight:register(t8);
StructuredBuffer<float> mods:register(t9);
StructuredBuffer<float> rgbHead:register(t10);
StructuredBuffer<float> semanticHead:register(t11);
StructuredBuffer<float> filterHead:register(t12);
StructuredBuffer<float> horizontal:register(t13);
RWStructuredBuffer<float> outputFeature:register(u0);
RWTexture2D<float4> outputImage:register(u1);
SamplerState bilinear:register(s0);
cbuffer Settings:register(b0){
 uint aw,ah,cw,ch; uint dw,dh,cin,cout; uint kernel,dilation,woff,boff;
 uint op,sw,sh,activation;
 float4 command; // incremental xy and accumulated xy, in analysis pixels
 float horizon,center,outputW,outputH; // horizon=incremental time; center=elapsed time
};
uint idx(uint x,uint y,uint c,uint w,uint h){return (c*h+y)*w+x;}
float sig(float x){return 1/(1+exp(-clamp(x,-80.,80.)));}
float silu(float x){return x*sig(x);}
float cmd(uint i){
 if(i<4)return command[i]/float2(aw,ah)[i%2]*10;
 return i==4?horizon:center;
}
float filterCmd(uint i){return i<4?command[i]*.5:(i==4?horizon:center);}
float sampleHorizontal(float2 q,uint c){
 int2 p=int2(floor(q));float2 f=frac(q);
 int2 a=clamp(p,int2(0,0),int2(sw-1,sh-1)),b=clamp(p+1,int2(0,0),int2(sw-1,sh-1));
 return lerp(lerp(horizontal[idx(a.x,a.y,c,sw,sh)],horizontal[idx(b.x,a.y,c,sw,sh)],f.x),
 lerp(horizontal[idx(a.x,b.y,c,sw,sh)],horizontal[idx(b.x,b.y,c,sw,sh)],f.x),f.y);
}
// Exact PyTorch pixel_shuffle at analysis resolution; interpolate only
// the learned residual and logits for native-resolution presentation.
float shuffled(bool semantic,int2 p,uint c){
 p=clamp(p,int2(0,0),int2(aw-1,ah-1));uint k=c*4+uint(p.y%2)*2+uint(p.x%2);
 uint i=idx(p.x/2,p.y/2,k,cw,ch);
 return semantic?semanticHead[i]:rgbHead[i];
}
float head(bool semantic,float2 uv,uint c){
 float2 q=uv*float2(aw,ah)-.5;int2 p=int2(floor(q));float2 f=frac(q);
 return lerp(lerp(shuffled(semantic,p,c),shuffled(semantic,p+int2(1,0),c),f.x),
 lerp(shuffled(semantic,p+int2(0,1),c),shuffled(semantic,p+int2(1,1),c),f.x),f.y);
}
[numthreads(8,8,1)]
void CSMain(uint3 id:SV_DispatchThreadID){
 if(id.x>=dw||id.y>=dh||id.z>=cout)return;
 uint c=id.z;float2 uv=(float2(id.xy)+.5)/float2(dw,dh);
 uint i=idx(id.x,id.y,c,dw,dh);
 float v=0;
 if(op==0){
  uint src=c/4;float2 q=(float2(id.xy*2+uint2(c%2,(c/2)%2))+.5)/float2(aw,ah);
  if(src<3)v=prevFrame.SampleLevel(bilinear,q,0)[src];
  else if(src<6)v=curFrame.SampleLevel(bilinear,q,0)[src-3];
  else v=motionField.SampleLevel(bilinear,q,0)[src-6]/float2(sw,sh)[src-6]*10;
 }else if(op==1||op==2||op==3||op==4){
  v=weights[boff+c];int rad=int(kernel/2);
  [loop]for(uint j=0;j<cin;j++)
  [loop]for(uint ky=0;ky<kernel;ky++)
  [loop]for(uint kx=0;kx<kernel;kx++){
   int2 p=int2(id.xy)+(int2(kx,ky)-rad)*int(dilation);
   if(any(p<0)||any(p>=int2(dw,dh)))continue;
   float x=0;uint a=idx(p.x,p.y,j%20,dw,dh);
   if(op==1)x=inputFeature[idx(p.x,p.y,j,dw,dh)];
   else if(j<20)x=anchor[a];
   else if(j<40){
    if(op==4)x=inputFeature[a];
    else {x=hidden[a];if(op==3)x*=gates[a];}
   }else x=cmd(j-40);
   v+=x*weights[woff+((c*cin+j)*kernel+ky)*kernel+kx];
  }
  if(activation>=4){uint m=(activation-4)*40+c;v=v*(1+mods[m])+mods[m+20];}
  if(activation==1||activation>=5)v=silu(v);
  else if(activation==2||activation==4)v=tanh(v);
  else if(activation==3)v=sig(v);
 }else if(op==5||op==6){
  v=weights[boff+c];
  [loop]for(uint j=0;j<cin;j++){
   float x=0;
   if(cin==12){x=cmd(j%6);if(j>=6)x=sign(x)*log(1+abs(x));}
   else if(cin==6)x=filterCmd(j);
   else x=inputFeature[j];
   v+=x*weights[woff+c*cin+j];
  }
  if(activation==1)v=silu(v);
 }else if(op==7){
  float u=gates[idx(id.x,id.y,c+20,dw,dh)];v=lerp(hidden[i],inputFeature[i],u);
 }else if(op==8){
  v=inputFeature[i];
 }else if(op==9){
  float k[11],mx=-1e20,sum=0;
  [unroll]for(uint j=0;j<11;j++)mx=max(mx,filterHead[j]);
  [unroll]for(uint j2=0;j2<11;j2++){k[j2]=exp(filterHead[j2]-mx);sum+=k[j2];}
  [unroll]for(int tap=-5;tap<=5;tap++)
   v+=curFrame.SampleLevel(bilinear,uv+float2(float(tap)/aw,0),0)[c]*k[tap+5]/max(sum,1e-8);
 }else{
  float3 src=curFrame.Load(int3(id.xy,0)).rgb;
  float3 rgb=saturate(src+tanh(float3(head(false,uv,0),head(false,uv,1),head(false,uv,2))));
  float logit[5],mx=-1e20,sum=0;
  [unroll]for(uint j=0;j<5;j++){logit[j]=head(true,uv,j);mx=max(mx,logit[j]);}
  [unroll]for(uint j2=0;j2<5;j2++){logit[j2]=exp(logit[j2]-mx);sum+=logit[j2];}
  float mixLogit=weights[71051];
  [unroll]for(uint j3=0;j3<5;j3++){logit[j3]/=max(sum,1e-8);mixLogit+=logit[j3]*weights[71046+j3];}
  float alpha=logit[0]*(.85+.15*sig(mixLogit));
  float k[11],km=-1e20,ks=0;
  [unroll]for(uint j4=0;j4<11;j4++)km=max(km,filterHead[11+j4]);
  [unroll]for(uint j5=0;j5<11;j5++){k[j5]=exp(filterHead[11+j5]-km);ks+=k[j5];}
  float3 filtered=0;
  [unroll]for(int tap=-5;tap<=5;tap++){
   float2 q=float2(id.xy)+float2(0,float(tap)*sh/ah);
   filtered+=float3(sampleHorizontal(q,0),sampleHorizontal(q,1),sampleHorizontal(q,2))*k[tap+5]/max(ks,1e-8);
  }
  // Extra display-only protection, outside recurrent state.
  float protect=smoothstep(.6,.95,logit[3]+logit[4]);
  outputImage[id.xy]=float4(lerp(lerp(rgb,filtered,alpha),src,protect),1);return;
 }
 outputFeature[i]=v;
}
