// MouseSemantic V2 Action. OIHW float32 weights from the selected checkpoint.
// Low-resolution neural analysis, native RGB reconstruction.
Texture2D<float4> prevFrame:register(t0);
Texture2D<float4> curFrame:register(t1);
Texture2D<float2> motionField:register(t2);
StructuredBuffer<float> inputFeature:register(t3);
StructuredBuffer<float> coarseMask:register(t4);
StructuredBuffer<float> weights:register(t5);
StructuredBuffer<float> decoderOutput:register(t6);
StructuredBuffer<float> detailMask:register(t7);
Texture2D<float> staticWeight:register(t8);
StructuredBuffer<float> mods:register(t9);
RWStructuredBuffer<float> outputFeature:register(u0);
RWTexture2D<float4> outputImage:register(u1);
SamplerState bilinear:register(s0);
cbuffer Settings:register(b0){
 uint aw,ah,cw,ch;uint dw,dh,cin,cout;uint kernel,dilation,woff,boff;
 uint op,sw,sh,activation;float4 camera;float horizon,center,outputW,outputH;
};
uint Idx(uint x,uint y,uint c,uint w,uint h){return (c*h+y)*w+x;}
float B(StructuredBuffer<float> buf,float2 uv,uint c,uint w,uint h){
 float2 q=uv*float2(w,h)-.5;int2 p=int2(floor(q));float2 f=frac(q);
 int2 a=clamp(p,int2(0,0),int2(w-1,h-1)),b=clamp(p+1,int2(0,0),int2(w-1,h-1));
 return lerp(lerp(buf[Idx(a.x,a.y,c,w,h)],buf[Idx(b.x,a.y,c,w,h)],f.x),
             lerp(buf[Idx(a.x,b.y,c,w,h)],buf[Idx(b.x,b.y,c,w,h)],f.x),f.y);
}
float Prob(float2 uv,uint k,bool finalMask){
 float l[5],m=-1e20,s=0;
 [unroll]for(uint j=0;j<5;j++){l[j]=B(coarseMask,uv,j,cw,ch)+(finalMask?B(detailMask,uv,j,aw,ah):0);m=max(m,l[j]);}
 [unroll]for(uint j=0;j<5;j++){l[j]=exp(l[j]-m);s+=l[j];}
 return l[k]/max(s,1e-8);
}
float Command(uint k){
 if(k==4)return horizon;
 if(k==5)return min(horizon*horizon,16.);
 float4 c=camera/float4(sw,sh,sw,sh)*10;
 return c[k];
}
float3 Raw(float2 uv){
 float4 d;
 [unroll]for(uint i=0;i<4;i++)d[i]=tanh(B(decoderOutput,uv,i,cw,ch))*.5;
 float3 logits=float3(B(decoderOutput,uv,4,cw,ch),B(decoderOutput,uv,5,cw,ch),B(decoderOutput,uv,6,cw,ch));
 float3 mix=exp(logits-max(logits.x,max(logits.y,logits.z)));mix/=max(dot(mix,float3(1,1,1)),1e-8);
 float3 residual=float3(B(decoderOutput,uv,7,cw,ch),B(decoderOutput,uv,8,cw,ch),B(decoderOutput,uv,9,cw,ch));
 return curFrame.SampleLevel(bilinear,uv+d.xy,0).rgb*mix.x+
 prevFrame.SampleLevel(bilinear,uv+d.zw,0).rgb*mix.y+
 curFrame.SampleLevel(bilinear,uv,0).rgb*mix.z+.15*tanh(residual);
}
float SiLU(float v){return v/(1+exp(-clamp(v,-80.,80.)));}
[numthreads(8,8,1)]
void CSMain(uint3 id:SV_DispatchThreadID){
 if(id.x>=dw||id.y>=dh||id.z>=cout)return;
 float2 uv=(float2(id.xy)+.5)/float2(dw,dh);uint c=id.z;
 float v=0;
 if(op==0){
  if(c<3)v=prevFrame.SampleLevel(bilinear,uv,0)[c];
  else if(c<6)v=curFrame.SampleLevel(bilinear,uv,0)[c-3];
  else v=motionField.SampleLevel(bilinear,uv,0)[c-6]/float2(sw,sh)[c-6]*10;
 }else if(op==1){
  v=weights[boff+c];int r=int(kernel/2);
  [loop]for(uint j=0;j<cin;j++)
   [loop]for(uint ky=0;ky<kernel;ky++)
    [loop]for(uint kx=0;kx<kernel;kx++){
     int2 p=int2(id.xy)+(int2(kx,ky)-r)*int(dilation);
     if(all(p>=0)&&all(p<int2(dw,dh)))v+=inputFeature[Idx(p.x,p.y,j,dw,dh)]*weights[woff+((c*cin+j)*kernel+ky)*kernel+kx];
    }
  if(activation>=3){uint m=(activation-3)*48+c;v=v*(1+mods[m])+mods[m+24];}
  if(activation!=0)v=SiLU(v);
 }else if(op==2){
  if(c<3)v=curFrame.SampleLevel(bilinear,uv,0)[c];
  else if(c<8)v=Prob(uv,c-3,false);
  else v=c==8?2*float(id.x)/max(1u,dw-1)-1:2*float(id.y)/max(1u,dh-1)-1;
 }else if(op==4){
  // Decoder receives the same 13 image/flow/semantic channels plus six action channels.
  if(c>=13)v=Command(c-13);
  else {
   [unroll]for(uint y=0;y<2;y++)[unroll]for(uint x=0;x<2;x++){
    float2 q=(float2(id.xy*2+uint2(x,y))+.5)/float2(aw,ah);
    if(c<3)v+=prevFrame.SampleLevel(bilinear,q,0)[c]*.25;
    else if(c<6)v+=curFrame.SampleLevel(bilinear,q,0)[c-3]*.25;
    else if(c<8)v+=motionField.SampleLevel(bilinear,q,0)[c-6]/float2(sw,sh)[c-6]*2.5;
    else v+=Prob(q,c-8,true)*.25;
   }
  }
 }else if(op==5){
  v=weights[boff+c];
  [loop]for(uint j=0;j<cin;j++){
   float a;
   if(cin==10){a=Command(j%5);if(j>=5)a=sign(a)*log(1+abs(a));}
   else a=inputFeature[j];
   v+=a*weights[woff+c*cin+j];
  }
  if(activation!=0)v=SiLU(v);
 }else if(op==6){
  if(c<3)v=Raw(uv)[c];
  else if(c<6)v=curFrame.SampleLevel(bilinear,uv,0)[c-3];
  else if(c<8)v=Prob(uv,c-3,true);
  else v=c==8?2*float(id.x)/max(1u,dw-1)-1:2*float(id.y)/max(1u,dh-1)-1;
 }else{
  float3 native=curFrame.Load(int3(id.xy,0)).rgb;
  // Explicit center and high-confidence native HUD protections complement learned masks.
  if(center>0&&length((uv-.5)*float2(outputW,outputH))<=center){outputImage[id.xy]=float4(native,1);return;}
  float4 d;
  [unroll]for(uint k=0;k<4;k++)d[k]=B(inputFeature,uv,k,aw,ah);
  float a=saturate(Prob(uv,3,true)+Prob(uv,4,true)+.2*tanh(d.w));
  a=max(a,smoothstep(.9,.99,staticWeight.Load(int3(id.xy,0))));
  outputImage[id.xy]=float4(lerp(saturate(Raw(uv)+.08*tanh(d.xyz)),native,a),1);
  return;
 }
 outputFeature[Idx(id.x,id.y,c,dw,dh)]=v;
}
