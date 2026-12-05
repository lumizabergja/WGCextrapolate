// Extrap2 backward-flow warp, ported from extrap2/src/kernels.cu.
// The existing V133 conversion shader has already decoded S10.5 to pixels.
Texture2D<float4> currentFrame:register(t0);
Texture2D<float2> backwardFlow:register(t1);
Texture2D<float4> previousFrame:register(t2);
SamplerState samp:register(s0);
cbuffer Settings:register(b0){float horizon;float2 motionInv;float maxMotion;float top;float bottom;float centerRadius;float aspect;float priorScale;float2 gridExtent;float fastMode;};
struct V{float4 p:SV_Position;float2 uv:TEXCOORD0;};
V VS(uint id:SV_VertexID){
    V o;float2 p=float2(id==2?3.0:-1.0,id==1?3.0:-1.0);
    o.p=float4(p,0,1);o.uv=float2((p.x+1)*0.5,1-(p.y+1)*0.5);return o;
}
float2 flowAt(int2 g,int2 extent) {
    return backwardFlow.Load(int3(clamp(g,int2(0,0),extent-1),0));
}
float4 colorAt(int2 p,int2 extent) {
    return currentFrame.Load(int3(clamp(p,int2(0,0),extent-1),0));
}
float4 PS(V i):SV_Target {
    uint w,h,fw,fh;currentFrame.GetDimensions(w,h);backwardFlow.GetDimensions(fw,fh);
    int2 extent=int2(w,h);int2 flowExtent=int2(fw,fh);
    int2 pixel=clamp(int2(i.uv*float2(w,h)),int2(0,0),extent-1);
    float4 base=colorAt(pixel,extent);
    if(horizon<=0.00001)return base;
    float2 g=(float2(pixel)+0.5)/4.0-0.5;
    int2 g0=int2(floor(g));float2 t=frac(g);
    float2 a=flowAt(g0,flowExtent),b=flowAt(g0+int2(1,0),flowExtent);
    float2 c=flowAt(g0+int2(0,1),flowExtent),d=flowAt(g0+int2(1,1),flowExtent);
    float2 v=lerp(lerp(a,b,t.x),lerp(c,d,t.x),t.y)*clamp(horizon,0.0,1.5);
    float limit=0.08*float(max(w,h));float m=length(v);
    if(m>limit)v*=limit/m;
    float2 q=float2(pixel)+v;int2 q0=int2(floor(q));float2 f=frac(q);
    float4 x=lerp(colorAt(q0,extent),colorAt(q0+int2(1,0),extent),f.x);
    float4 y=lerp(colorAt(q0+int2(0,1),extent),colorAt(q0+int2(1,1),extent),f.x);
    return float4(lerp(x,y,f.y).rgb,1.0);
}
