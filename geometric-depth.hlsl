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
RWTexture2D<float> dst:register(u0);
[numthreads(8,8,1)]void CSMain(uint3 id:SV_DispatchThreadID){
 if(id.x>=ww||id.y>=wh)return;
 float2 a=Anchor(float2(id.xy));
 float2 v=Flow(int2(round(a)));
 float2 uv=(a+.5)/float2(ww,wh);
 float2 g=float2(gx,gy)-Rot(float2(.5,.5));
 float2 residual=v-Rot(uv);
 float baseline=length(g),d=dot(residual,g)/max(baseline,.001);
 float perp=length(residual-g*d/max(baseline,.001));
 // Scale is unobservable from monocular images: fix median depth to four
 // arbitrary units. Reject low parallax, opposing and non-lateral flow.
 float z=1000.;
 if(baseline>=1.5 && d>=.5 && perp<=max(.75,.35*d)){
   z=clamp(4.*baseline/d,.2,100.);
 }
 // Non-inverted D3D perspective depth, near .1 and far 1000.
 const float q=1000./999.9;
 dst[id.xy]=saturate(q-.1*q/z);
}
