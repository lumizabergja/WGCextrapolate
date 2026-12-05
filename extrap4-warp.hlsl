// Extrap4 Grid4: regular screen-space mesh with vertex-stage backward warp.
// Geometry remains fixed: only the source UV changes, so triangles never fold.
Texture2D<float4> currentFrame:register(t0);
Texture2D<float2> backwardFlow:register(t1);
SamplerState samp:register(s0);
cbuffer Settings:register(b0){float horizon;float2 motionInv;float maxMotion;float top;float bottom;float centerRadius;float aspect;float priorScale;float2 gridExtent;float fastMode;};
struct V{float4 p:SV_Position;noperspective float2 uv:TEXCOORD0;};
V VS(uint id:SV_VertexID,uint row:SV_InstanceID){
    V o;
    // Real frame: retain the original full-screen triangle.
    if(horizon<=0.00001){
        float2 p=float2(id==2?3.0:-1.0,id==1?3.0:-1.0);
        o.p=float4(p,0,1);o.uv=float2((p.x+1)*0.5,1-(p.y+1)*0.5);return o;
    }
    // Each instance is an independent two-vertex-wide triangle strip.
    float2 extent=round(1.0/motionInv);
    float2 pixel=min(float2(id/2,row+(id&1))*4.0,extent);
    float2 uv=pixel*motionInv;
    float2 v=backwardFlow.SampleLevel(samp,pixel/(4.0*gridExtent),0)*clamp(horizon,0.0,1.5);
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
