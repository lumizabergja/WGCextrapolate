// Offline GPU fusion contract. Backward NVOFA vectors: current -> previous,
// S10.5 source-pixel units on a 2x2 grid. Depths and intrinsics already
// resampled to source extent, cameras share a common world scale.
// Dispatch Fusion once per real pair; DepthPass/OwnerPass/Resolve for each horizon.
// Clear zkeys and owners to 0xffffffff before each horizon; UAV barriers between passes.
cbuffer Params:register(b0){
 uint width,height,gridW,gridH;
 float4 prevK,curK,targetK; // fx fy cx cy
 float4 prevR0,prevR1,prevR2; // world-to-camera rows, last element translation
 float4 curR0,curR1,curR2;
 float4 targetR0,targetR1,targetR2;
 float horizon,minConfidence,maxRelativeMotion,pad;
};
Texture2D<float> prevDepth:register(t0);
Texture2D<float> curDepth:register(t1);
Texture2D<float> prevConf:register(t2);
Texture2D<float> curConf:register(t3);
Texture2D<int2> backward:register(t4);
Texture2D<float4> curColor:register(t5);
Texture2D<uint> protection:register(t6);
Texture2D<int2> forward:register(t7);
RWTexture2D<float4> worldPoint:register(u0);
RWTexture2D<float4> worldMotion:register(u1);
RWTexture2D<uint> zkeys:register(u2);
RWTexture2D<uint> owners:register(u3);
RWTexture2D<float4> outColor:register(u4);
RWTexture2D<float> outDepth:register(u5);
RWTexture2D<float4> outXYZ:register(u6);
RWTexture2D<float4> outMotion:register(u7);
bool inside(float2 p){return all(p>=0)&&all(p<=float2(width-1,height-1));}
bool depthOk(float z,float c){return isfinite(z)&&z>1e-5&&isfinite(c)&&c>=minConfidence;}
float3 unproject(float2 p,float z,float4 k,float4 r0,float4 r1,float4 r2){
 float3 q=float3((p-k.zw)*z/k.xy,z)-float3(r0.w,r1.w,r2.w);
 return q.x*r0.xyz+q.y*r1.xyz+q.z*r2.xyz;
}
float2 readFlow(bool reverse,int2 p){return reverse?float2(backward.Load(int3(p,0))):float2(forward.Load(int3(p,0)));}
float2 vectorAt(bool reverse,float2 p){
 float2 q=(p+.5)*.5-.5;int2 a=int2(floor(q));float2 t=frac(q);
 int2 hi=int2(gridW-1,gridH-1),lo=int2(0,0);
 float2 v0=lerp(readFlow(reverse,clamp(a,lo,hi)),readFlow(reverse,clamp(a+int2(1,0),lo,hi)),t.x);
 float2 v1=lerp(readFlow(reverse,clamp(a+int2(0,1),lo,hi)),readFlow(reverse,clamp(a+int2(1,1),lo,hi)),t.x);
 return lerp(v0,v1,t.y)/32.0;
}
[numthreads(8,8,1)] void Fusion(uint3 tid:SV_DispatchThreadID){
 uint2 p=tid.xy;if(p.x>=width||p.y>=height)return;
 worldPoint[p]=0;worldMotion[p]=0;
 float z=curDepth[p],c=curConf[p];
 if(protection[p]!=0||!depthOk(z,c))return;
 float3 now=unproject(float2(p),z,curK,curR0,curR1,curR2);
 if(!all(isfinite(now)))return;
 worldPoint[p]=float4(now,1);
 float2 b=vectorAt(true,float2(p)),old=float2(p)+b;
 if(!inside(old))return;
 // Reject mismatches with bidirectional flow; nearest depth avoids blending edges.
 if(length(b+vectorAt(false,old))>1.5)return;
 int2 ip=int2(round(old));
 float d=prevDepth.Load(int3(ip,0)),c0=prevConf.Load(int3(ip,0));
 if(!depthOk(d,c0))return;
 float3 before=unproject(old,d,prevK,prevR0,prevR1,prevR2);
 float3 v=now-before;
 if(!all(isfinite(v))||length(v)>maxRelativeMotion*z)return;
 worldMotion[p]=float4(v,1);
}
bool project(uint2 p,out uint2 target,out float z,out float3 pos){
 target=0;z=0;pos=0;
 float4 base=worldPoint[p];if(base.w==0)return false;
 float4 mv=worldMotion[p];pos=base.xyz+(mv.w>0?mv.xyz*horizon:0);
 float3 c=float3(dot(targetR0.xyz,pos)+targetR0.w,dot(targetR1.xyz,pos)+targetR1.w,dot(targetR2.xyz,pos)+targetR2.w);
 z=c.z;if(!all(isfinite(c))||z<=1e-5)return false;
 float2 uv=targetK.xy*c.xy/z+targetK.zw;
 if(!inside(uv))return false;target=uint2(round(uv));return true;
}
[numthreads(8,8,1)] void DepthPass(uint3 tid:SV_DispatchThreadID){
 uint2 p=tid.xy;if(p.x>=width||p.y>=height)return;
 uint2 q;float z;float3 pos;if(!project(p,q,z,pos))return;
 uint old;InterlockedMin(zkeys[q],asuint(z),old);
}
[numthreads(8,8,1)] void OwnerPass(uint3 tid:SV_DispatchThreadID){
 uint2 p=tid.xy;if(p.x>=width||p.y>=height)return;
 uint2 q;float z;float3 pos;if(!project(p,q,z,pos))return;
 if(asuint(z)!=zkeys[q])return;
 uint old;InterlockedMin(owners[q],p.y*width+p.x,old);
}
[numthreads(8,8,1)] void Resolve(uint3 tid:SV_DispatchThreadID){
 uint2 p=tid.xy;if(p.x>=width||p.y>=height)return;
 outColor[p]=0;outDepth[p]=0;outXYZ[p]=0;outMotion[p]=0;
 // HUD gets original color, no invented 3D geometry.
 if(protection[p]!=0){outColor[p]=curColor[p];return;}
 uint owner=owners[p];if(owner==0xffffffff||owner>=width*height)return;
 uint2 src=uint2(owner%width,owner/width),q;float z;float3 pos;
 if(!project(src,q,z,pos)||any(q!=p))return;
 float4 mv=worldMotion[src];outColor[p]=curColor[src];outDepth[p]=z;
 outXYZ[p]=float4(pos,mv.w>0?2:1);outMotion[p]=float4(mv.xyz*horizon,mv.w);
}
