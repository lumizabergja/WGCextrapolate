// One group per 8x8 capture block. Displacements point from current to previous.
Texture2D<float4> currentFrame : register(t0);
Texture2D<float4> previousFrame : register(t1);
RWTexture2D<float2> backwardPixels : register(u0);
cbuffer Extent : register(b0) { uint width; uint height; };
groupshared float scores[64];
groupshared int2 offsets[64];
groupshared float reference[16];
groupshared int2 seed;

float luma(float3 color) { return dot(color,float3(.2126,.7152,.0722)); }
int2 inside(int2 p) { return clamp(p,0,int2(width,height)-1); }
int2 sampleOffset(uint k, int spacing) {
    return (int2(k%4,k/4)-1)*spacing-spacing/2;
}
float match(int2 center, int2 delta, int spacing) {
    float cost=0;
    [unroll] for(uint k=0;k<16;++k) {
        int2 p=inside(center+sampleOffset(k,spacing))+delta;
        cost+=abs(reference[k]-luma(previousFrame.Load(int3(inside(p),0)).rgb));
        if(any(p!=inside(p)))cost+=.08;
    }
    return cost+.0001*dot(float2(delta),float2(delta));
}
void selectBest(uint lane,float cost,int2 offset) {
    scores[lane]=cost; offsets[lane]=offset;
    GroupMemoryBarrierWithGroupSync();
    [unroll] for(uint step=32;step>0;step>>=1) {
        if(lane<step && scores[lane+step]<scores[lane]) {
            scores[lane]=scores[lane+step]; offsets[lane]=offsets[lane+step];
        }
        GroupMemoryBarrierWithGroupSync();
    }
    if(lane==0)seed=offsets[0];
    GroupMemoryBarrierWithGroupSync();
}
[numthreads(8,8,1)]
void Estimate(uint3 block:SV_GroupID,uint lane:SV_GroupIndex) {
    int2 center=int2(block.xy)*8+4;
    if(lane<16)reference[lane]=luma(currentFrame.Load(int3(inside(center+sampleOffset(lane,4)),0)).rgb);
    GroupMemoryBarrierWithGroupSync();
    int2 coarse=(int2(lane%7,lane/7)-3)*4;
    float cost=1e5;
    if(lane<49)cost=match(center,coarse,4);
    selectBest(lane,cost,coarse);
    if(lane<16)reference[lane]=luma(currentFrame.Load(int3(inside(center+sampleOffset(lane,2)),0)).rgb);
    GroupMemoryBarrierWithGroupSync();
    // Also test near zero for stationary foreground against a moving background.
    int2 fine=lane<49 ? seed+int2(lane%7,lane/7)-3 : int2((lane-49)%3,(lane-49)/3)-1;
    cost=1e5;
    if(lane<58)cost=match(center,fine,2);
    selectBest(lane,cost,fine);
    if(lane==0)backwardPixels[block.xy]=float2(seed);
}
