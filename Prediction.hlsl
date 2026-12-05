// UltraLite: dedicated fixed-cost path.
Texture2D<float4> currentFrame:register(t0);
Texture2D<float2> backwardFlow:register(t1);
Texture2D<float4> previousFrame:register(t2);
SamplerState samp:register(s0);
cbuffer Settings:register(b0){float horizon;float2 motionInv;float maxMotion;float top;float bottom;float centerRadius;float aspect;float priorScale;float2 gridExtent;float fastMode;};
struct V{float4 p:SV_Position;float2 uv:TEXCOORD0;nointerpolation float scene:TEXCOORD1;};
float2 flow(float2 uv){return backwardFlow.SampleLevel(samp,uv,0)*motionInv;}
float cutSample(float2 uv){float2 q=uv+flow(uv);if(any(q<0)||any(q>1))return 0;return dot(abs(currentFrame.SampleLevel(samp,uv,0).rgb-previousFrame.SampleLevel(samp,q,0).rgb),float3(.333333,.333333,.333333));}
V VS(uint id:SV_VertexID){
    V o;float2 p=float2(id==2?3.0:-1.0,id==1?3.0:-1.0);
    o.p=float4(p,0,1);o.uv=float2((p.x+1)*0.5,1-(p.y+1)*0.5);
    o.scene=0;
    if(horizon>0.00001){float e=cutSample(float2(.2,.3))+cutSample(float2(.8,.3))+cutSample(float2(.5,.5))+cutSample(float2(.2,.7))+cutSample(float2(.8,.7));o.scene=smoothstep(.19,.32,e*.2);}
    return o;
}
float4 PS(V i):SV_Target {
    float2 uv=i.uv;float4 base=currentFrame.SampleLevel(samp,uv,0);
    float2 center=(uv-.5)*float2(aspect,1);
    [branch] if(horizon<=0.00001 || i.scene>0.9 || uv.y<=top || uv.y>=1-bottom || dot(center,center)<=centerRadius*centerRadius)return base;
    float2 initial=flow(uv);
    float2 probe=initial;
    float best=1.0;
    // Probe the far side of a silhouette as well as the local inverse map.
    [loop] for(int k=0;k<6;++k) {
        if(k>=2) {
            float2 axis=k<4?float2(1,0):float2(0,1);
            probe=flow(uv+axis*((k%2)==0?1:-1)*8*motionInv);
            if(all(abs(probe-initial)<motionInv*.25))continue;
        }
        float2 source=uv+horizon*probe;
        float2 measured=flow(source);
        float2 history=source+measured;
        if(all(source>=0)&&all(source<=1)&&all(history>=0)&&all(history<=1)&&length(measured)<=maxMotion) {
            float4 color=currentFrame.SampleLevel(samp,source,0);
            float3 delta=abs(color.rgb-previousFrame.SampleLevel(samp,history,0).rgb);
            float error=max(delta.r,max(delta.g,delta.b))/.24+length(horizon*(measured-probe)/motionInv)/3;
            // Break close matches in favor of a moving edge reaching this pixel.
            float score=error+.04/(1+length(measured/motionInv));
            if(score<best){best=score;base=color;}
        }
        probe=measured;
    }
    return base;
}
