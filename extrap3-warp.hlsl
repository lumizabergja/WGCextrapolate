// Extrap3: hardware bilinear flow and color sampling, no previous color read.
// Existing flow texture contains decoded backward displacement in pixels.
Texture2D<float4> currentFrame:register(t0);
Texture2D<float2> backwardFlow:register(t1);
SamplerState samp:register(s0);
cbuffer Settings:register(b0){float horizon;float2 motionInv;float maxMotion;float top;float bottom;float centerRadius;float aspect;float priorScale;float2 gridExtent;float fastMode;};
struct V{float4 p:SV_Position;float2 uv:TEXCOORD0;};
V VS(uint id:SV_VertexID){
    V o;float2 p=float2(id==2?3.0:-1.0,id==1?3.0:-1.0);
    o.p=float4(p,0,1);o.uv=float2((p.x+1)*0.5,1-(p.y+1)*0.5);return o;
}
float4 PS(V i):SV_Target {
    // SV_Position is already at the output pixel center. The flow grid
    // transform matches Extrap2 even for dimensions not divisible by 4.
    float2 center=i.p.xy;
    float2 uv=center*motionInv;
    [branch] if(horizon<=0.00001)return currentFrame.SampleLevel(samp,uv,0);
    uint fw,fh;backwardFlow.GetDimensions(fw,fh);
    float2 v=backwardFlow.SampleLevel(samp,center/(4.0*float2(fw,fh)),0)*clamp(horizon,0.0,1.5);
    float limit=0.08/max(min(motionInv.x,motionInv.y),1e-8);
    float m2=dot(v,v);
    // Same displacement bound as Extrap2; reciprocal square root only
    // for vectors outside the normal range.
    [branch] if(m2>limit*limit)v*=limit*rsqrt(m2);
    float4 color=currentFrame.SampleLevel(samp,uv+v*motionInv,0);
    return float4(color.rgb,1.0);
}
