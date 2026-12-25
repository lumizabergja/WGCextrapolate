// NanoExtrap V1 as Direct3D 11 compute shaders + the warp that draws the frame.
#ifdef VK_TEST
#define FMT(x) [[vk::image_format(x)]]
#else
#define FMT(x)
#endif

cbuffer Params : register(b0) {
    uint inGroups; uint outGroups; uint weightOffset; uint biasOffset;
    uint lastLayer; float ratio; float2 pad;
};

static const uint W = 64, H = 36, PLANE = 64 * 36;
SamplerState linearClamp : register(s0);

Texture2D<float4> frameTex : register(t0);
Texture2D<float4> prevSmall : register(t1);
Texture2D<float4> curSmall : register(t2);
StructuredBuffer<float4> weights : register(t3);
StructuredBuffer<float4> src : register(t4);
Texture2D<float4> flowTex : register(t5);

FMT("rgba32f") RWTexture2D<float4> smallOut : register(u0);
RWStructuredBuffer<float4> dst : register(u1);
FMT("rgba16f") RWTexture2D<float4> flowOut : register(u2);

// Frame -> 64x36. Matches the model: a 256x144 image, then a bilinear
// 4x reduction, which reads the centre 2x2 of every 4x4 block.
[numthreads(8, 8, 1)]
void CSDown(uint3 id : SV_DispatchThreadID) {
    if (id.x >= W || id.y >= H) return;
    float sw, sh;
    frameTex.GetDimensions(sw, sh);
    int taps = (int)clamp(ceil(sw / 512.0), 1.0, 4.0);
    float3 sum = 0;
    for (int j = 0; j < 2; j++)
    for (int i = 0; i < 2; i++)
    for (int y = 0; y < taps; y++)
    for (int x = 0; x < taps; x++) {
        float2 p = float2(id.xy * 4 + uint2(1 + i, 1 + j)) + (float2(x, y) + 0.5) / taps;
        sum += frameTex.SampleLevel(linearClamp, p / float2(256, 144), 0).rgb;
    }
    smallOut[id.xy] = float4(sum / (4.0 * taps * taps), 1);
}

// Seven input channels: previous RGB, current RGB, future ratio.
[numthreads(8, 8, 1)]
void CSPack(uint3 id : SV_DispatchThreadID) {
    if (id.x >= W || id.y >= H) return;
    float3 a = prevSmall.Load(int3(id.xy, 0)).rgb;
    float3 b = curSmall.Load(int3(id.xy, 0)).rgb;
    uint i = id.y * W + id.x;
    dst[i] = float4(a, b.r);
    dst[PLANE + i] = float4(b.g, b.b, ratio, 0);
}

// One 3x3 convolution layer; four output channels per thread.
[numthreads(8, 8, 1)]
void CSConv(uint3 id : SV_DispatchThreadID) {
    if (id.x >= W || id.y >= H) return;
    float4 sum = weights[biasOffset + id.z];
    for (uint g = 0; g < inGroups; g++) {
        uint base = weightOffset + (id.z * inGroups + g) * 36;
        for (int ky = 0; ky < 3; ky++)
        for (int kx = 0; kx < 3; kx++) {
            int x = (int)id.x + kx - 1, y = (int)id.y + ky - 1;
            if (x < 0 || y < 0 || x >= (int)W || y >= (int)H) continue;
            float4 v = src[g * PLANE + y * W + x];
            uint o = base + (ky * 3 + kx) * 4;
            sum += v.x * weights[o] + v.y * weights[o + 1] + v.z * weights[o + 2] + v.w * weights[o + 3];
        }
    }
    if (lastLayer == 0) sum = sum / (1.0 + exp(-sum)); // SiLU
    dst[id.z * PLANE + id.y * W + id.x] = sum;
}

// Backward flow, in fractions of the frame size.
[numthreads(8, 8, 1)]
void CSFlow(uint3 id : SV_DispatchThreadID) {
    if (id.x >= W || id.y >= H) return;
    float2 v = src[id.y * W + id.x].xy;
    flowOut[id.xy] = float4(tanh(v) * 0.25 * ratio, 0, 0);
}

struct VSOut { float4 pos : SV_Position; float2 uv : TEXCOORD0; };

VSOut VSMain(uint id : SV_VertexID) {
    VSOut o;
    o.uv = float2((id << 1) & 2, id & 2);
    o.pos = float4(o.uv * float2(2, -2) + float2(-1, 1), 0, 1);
    return o;
}

// ratio == 0 draws the real captured frame untouched.
float4 PSMain(VSOut i) : SV_Target {
    float2 uv = i.uv;
    if (ratio > 0) {
        float2 d = 1.0 / float2(W,H);
        float2 f = flowTex.SampleLevel(linearClamp, uv, 0).xy * 0.5;
        f += 0.125 * (flowTex.SampleLevel(linearClamp, uv + float2(d.x,0), 0).xy +
                      flowTex.SampleLevel(linearClamp, uv - float2(d.x,0), 0).xy +
                      flowTex.SampleLevel(linearClamp, uv + float2(0,d.y), 0).xy +
                      flowTex.SampleLevel(linearClamp, uv - float2(0,d.y), 0).xy);
        uv += f * ratio * 0.4; // grid coordinates to UV, with conservative damping
    }
    return float4(frameTex.SampleLevel(linearClamp, uv, 0).rgb, 1);
}
