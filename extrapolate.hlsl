// Reference full-screen pixel shader, not compiled/tested against a GPU.
// Flow texture: decoded float2 backward displacement (current -> previous), in source pixels.
// Coordinates: normalized texture UVs. Flow grid must cover the same image as source.
Texture2D<float4> Current : register(t0);
Texture2D<float2> Backward : register(t1);
SamplerState LinearClamp : register(s0);
cbuffer Params : register(b0) { float2 invSourceSize; float alpha; float pad; };
float4 main(float4 position : SV_Position, float2 uv : TEXCOORD0) : SV_Target {
    float2 q0 = uv + alpha * Backward.SampleLevel(LinearClamp, uv, 0) * invSourceSize;
    float2 q1 = uv + alpha * Backward.SampleLevel(LinearClamp, saturate(q0), 0) * invSourceSize;
    float2 edge = min(q1, 1.0 - q1);
    float valid = saturate(min(edge.x / invSourceSize.x, edge.y / invSourceSize.y));
    // Border fallback only; production needs occlusion and scene-cut handling.
    return lerp(Current.SampleLevel(LinearClamp, uv, 0), Current.SampleLevel(LinearClamp, saturate(q1), 0), valid);
}
