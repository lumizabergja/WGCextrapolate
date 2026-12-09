// Fresh, single-pass input-conditioned synthesis. No separate late warp.
ByteAddressBuffer Anchor : register(t0);
ByteAddressBuffer Motion : register(t1);
cbuffer Parameters : register(b0) {
 uint W,H,RawPitch,FlowPitch;
 uint GridW,GridH,HasFlow,Pad;
 float Alpha,Focal,PastYaw,PastPitch;
 float LiveYaw,LivePitch,ResidualLimit,Pad2;
};
struct VertexOut { float4 position:SV_POSITION; };
VertexOut VS(uint id:SV_VertexID){VertexOut v;v.position=float4(id==2?3:-1,id==1?-3:1,0,1);return v;}
float2 Camera(float2 p,float yaw,float pitch){
 float2 q=(p-float2(W,H)*0.5)/Focal;
 return Focal*float2(-(1+q.x*q.x)*yaw+q.x*q.y*pitch,q.x*q.y*yaw-(1+q.y*q.y)*pitch);
}
float2 FlowAt(int2 p){p=clamp(p,int2(0,0),int2(GridW-1,GridH-1));uint v=Motion.Load(p.y*FlowPitch+p.x*4);
 return float2((int(v<<16)>>16),(int(v)>>16))/32.0;
}
float2 Backward(float2 p){float2 g=(p-1.0)*0.5;int2 i=int2(floor(g));float2 t=frac(g);return lerp(lerp(FlowAt(i),FlowAt(i+int2(1,0)),t.x),lerp(FlowAt(i+int2(0,1)),FlowAt(i+1),t.x),t.y);}
float2 Displacement(float2 p){float2 live=Camera(p,LiveYaw,LivePitch);if(HasFlow==0)return live;
 float2 residual=-Backward(p)-Camera(p,PastYaw,PastPitch);
 float len=length(residual);residual*=min(1.0,ResidualLimit/max(len,0.001));return residual*Alpha+live;
}
float3 Color(int2 p){p=clamp(p,int2(0,0),int2(W-1,H-1));uint a=Anchor.Load(p.y*RawPitch+p.x*4);
 return float3((a>>16)&255,(a>>8)&255,a&255)/255.0;
}
float3 SampleColor(float2 p){p=clamp(p,float2(0,0),float2(W-1,H-1));int2 i=int2(floor(p));float2 t=frac(p);return lerp(lerp(Color(i),Color(i+int2(1,0)),t.x),lerp(Color(i+int2(0,1)),Color(i+1),t.x),t.y);}
float4 PS(VertexOut v):SV_TARGET{float2 p=v.position.xy-0.5;float2 q=p;[unroll] for(int i=0;i<2;i++)q=p-Displacement(q);return float4(SampleColor(q),1);}
