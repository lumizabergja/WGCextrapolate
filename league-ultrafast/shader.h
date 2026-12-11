#pragma once
inline constexpr char shaders[] = R"HLSL(
cbuffer Config : register(b0) {
 uint2 size; uint grid; uint protectHUD;
 float factor; float strength; float2 pad;
};
Texture2D<float4> currentFrame : register(t0);
Texture2D<float4> previousFrame : register(t1);
Texture2D<float4> motion : register(t2);
RWTexture2D<float4> flowOut : register(u0);
SamplerState linearClamp : register(s0);
float luma(float3 c) { return dot(c,float3(.2126,.7152,.0722)); }
int2 bounded(int2 p) { return clamp(p,int2(0,0),int2(size)-1); }
float cur(int2 p) { return luma(currentFrame.Load(int3(bounded(p),0)).rgb); }
float prev(int2 p) { return luma(previousFrame.Load(int3(bounded(p),0)).rgb); }
float score(int2 p,int2 d) {
 float e=abs(cur(p)-prev(p+d))*2;
 e+=abs(cur(p+int2(-3,0))-prev(p+int2(-3,0)+d));
 e+=abs(cur(p+int2(3,0))-prev(p+int2(3,0)+d));
 e+=abs(cur(p+int2(0,-3))-prev(p+int2(0,-3)+d));
 e+=abs(cur(p+int2(0,3))-prev(p+int2(0,3)+d));
 return e/6 + .00045*(abs(d.x)+abs(d.y));
}
[numthreads(8,8,1)]
void Flow(uint3 id:SV_DispatchThreadID) {
 uint2 cells=(size+grid-1)/grid;
 if(any(id.xy>=cells)) return;
 int2 p=bounded(int2(id.xy*grid+grid/2));
 float zero=score(p,int2(0,0));
 if(zero<.013) {flowOut[id.xy]=float4(0,0,0,0);return;}
 int2 best=int2(0,0);float err=zero;
 [unroll] for(int s=0;s<3;s++) {
  int step=8>>s; int2 base=best;
  [unroll] for(int y=-1;y<=1;y++) [unroll] for(int x=-1;x<=1;x++) {
   int2 d=base+int2(x,y)*step; float cost=score(p,d);
   if(cost<err){err=cost;best=d;}
  }
 }
 float confidence=saturate((zero-err-.008)*14)*saturate(1-err*7);
 flowOut[id.xy]=float4(float2(best),confidence,0);
}
struct Vert { float4 pos:SV_Position; float2 uv:TEXCOORD0; };
Vert VS(uint id:SV_VertexID) {
 Vert o;float2 p=float2((id<<1)&2,id&2);o.uv=p;
 o.pos=float4(p*float2(2,-2)+float2(-1,1),0,1);return o;
}
float4 PS(Vert i):SV_Target {
 float2 uv=i.uv;
 float4 real=currentFrame.SampleLevel(linearClamp,uv,0);
 if(factor<=0) return float4(real.rgb,1);
 if(protectHUD!=0 && ((uv.y>.73 && uv.x>.79) || (uv.y>.83 && uv.x>.23 && uv.x<.77) || (uv.y<.07 && uv.x>.33 && uv.x<.67))) return float4(real.rgb,1);
 float2 cells=float2((size+grid-1)/grid);
 float2 fuv=(uv*float2(size))/(grid*cells);
 float4 m=motion.SampleLevel(linearClamp,fuv,0);
 float2 dest=uv+m.xy*factor*m.z*strength/float2(size);
 if(any(dest<0)||any(dest>1)) return float4(real.rgb,1);
 return float4(currentFrame.SampleLevel(linearClamp,dest,0).rgb,1);
}
)HLSL";