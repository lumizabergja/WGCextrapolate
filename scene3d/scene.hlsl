Texture2D<float4> Color:register(t0);Texture2D<float> Depth:register(t1);SamplerState Samp:register(s0);
cbuffer Params:register(b0){float yaw,pitch,tanHalfX,tanHalfY;float2 grid;float2 pad;};
struct V{float4 pos:SV_Position;float2 uv:TEXCOORD0;float z:TEXCOORD1;};
V sceneVS(uint id:SV_VertexID){
 const uint2 corner[6]={uint2(0,0),uint2(1,0),uint2(0,1),uint2(0,1),uint2(1,0),uint2(1,1)};
 uint cell=id/6;float2 uv=(float2(cell%(uint)grid.x,cell/(uint)grid.x)+corner[id%6])/grid;
 float z=clamp(1.0/max(Depth.SampleLevel(Samp,uv,0),.01),.001,100.0);
 float3 p=float3((2*uv.x-1)*tanHalfX,(1-2*uv.y)*tanHalfY,1)*z;
 float sy=sin(yaw),cy=cos(yaw),sp=sin(pitch),cp=cos(pitch);p=float3(cy*p.x-sy*p.z,p.y,sy*p.x+cy*p.z);p=float3(p.x,cp*p.y-sp*p.z,sp*p.y+cp*p.z);
 V o;o.pos=float4(p.x/tanHalfX,p.y/tanHalfY,p.z-.0001,p.z);o.uv=uv;o.z=z;return o;
}
[maxvertexcount(3)]void sceneGS(triangle V v[3],inout TriangleStream<V> s){float lo=min(v[0].z,min(v[1].z,v[2].z)),hi=max(v[0].z,max(v[1].z,v[2].z));if(hi>lo*1.8||v[0].pos.w<=0||v[1].pos.w<=0||v[2].pos.w<=0)return;s.Append(v[0]);s.Append(v[1]);s.Append(v[2]);s.RestartStrip();}
V baseVS(uint id:SV_VertexID){V o;float2 u=float2((id<<1)&2,id&2);o.pos=float4(u*float2(2,-2)+float2(-1,1),0,1);o.uv=u;o.z=1;return o;}
float4 pixel(V v):SV_Target{return Color.Sample(Samp,v.uv);}
