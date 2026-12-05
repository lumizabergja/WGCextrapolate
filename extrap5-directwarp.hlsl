// DirectWarp: fixed screen geometry with raw signed S10.5 vector reads.
// Sample vertices at optical flow cell centers plus clamped screen boundaries.
Texture2D<float4> currentFrame:register(t0);
ByteAddressBuffer packedFlow:register(t1);
SamplerState samp:register(s0);
cbuffer Settings:register(b0){float horizon;float2 motionInv;float maxMotion;float top;float bottom;float centerRadius;float aspect;float priorScale;float2 gridExtent;float fastMode;};
struct V{float4 p:SV_Position;noperspective float2 uv:TEXCOORD0;};
V VS(uint id:SV_VertexID,uint row:SV_InstanceID){
    V o;
    if(horizon<=0.00001){
        float2 p=float2(id==2?3.0:-1.0,id==1?3.0:-1.0);
        o.p=float4(p,0,1);o.uv=float2((p.x+1)*0.5,1-(p.y+1)*0.5);return o;
    }
    float2 extent=round(1.0/motionInv);
    uint2 node=uint2(id/2,row+(id&1));
    uint2 grid=uint2(gridExtent);
    uint2 cell=uint2(clamp(int2(node)-1,int2(0,0),int2(grid)-1));
    float2 pixel=clamp(float2(node)*4.0-2.0,0.0,extent);
    float2 uv=pixel*motionInv;
    uint packed=packedFlow.Load(4*(cell.y*grid.x+cell.x));
    float2 v=float2(asint(packed<<16)>>16,asint(packed)>>16)*(clamp(horizon,0.0,1.5)/32.0);
    float limit=0.08*max(extent.x,extent.y);
    float m2=dot(v,v);
    if(m2>limit*limit)v*=limit*rsqrt(m2);
    o.p=float4(uv.x*2.0-1.0,1.0-uv.y*2.0,0,1);
    o.uv=uv+v*motionInv;
    return o;
}
float4 PS(V i):SV_Target {
    return float4(currentFrame.SampleLevel(samp,i.uv,0).rgb,1.0);
}
