Texture2D<float2> mv:register(t0);
cbuffer C:register(b0){uint ww,wh;float tx,ty;float yaw,pitch,gx,gy;float alpha;};
float2 Flow(int2 p){return mv.Load(int3(clamp(p,int2(0,0),int2(ww-1,wh-1)),0));}
float2 Rot(float2 uv){
 float sy,cy,sp,cp;sincos(yaw,sy,cy);sincos(pitch,sp,cp);
 float3 r=float3((uv.x*2-1)*tx,(1-uv.y*2)*ty,1);
 float3 q=float3(cy*r.x+sy*sp*r.y+sy*cp*r.z,cp*r.y-sp*r.z,-sy*r.x+cy*sp*r.y+cy*cp*r.z);
 return (.5+float2(q.x/tx,-q.y/ty)*(.5/max(q.z,.01))-uv)*float2(ww,wh);
}
float2 Anchor(float2 p){
 float2 a=p;
 [unroll] for(int j=0;j<2;++j) a=p+alpha*Flow(int2(round(a)));
 return clamp(a,0,float2(ww-1,wh-1));
}
RWTexture2D<float2> dst:register(u0);
[numthreads(8,8,1)]void CSMain(uint3 id:SV_DispatchThreadID){
 if(id.x>=ww||id.y>=wh)return;
 // Backward flow at the estimated anchor location, in work pixels.
 dst[id.xy]=Flow(int2(round(Anchor(float2(id.xy)))));
}
