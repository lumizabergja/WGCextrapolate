#include "kernels.h"
static constexpr int kGrid = 4;
__global__ void k_gray(const uint8_t* src, size_t sp, uint8_t* dst, size_t dp, int w, int h) {
  int x = blockIdx.x * blockDim.x + threadIdx.x;
  int y = blockIdx.y * blockDim.y + threadIdx.y;
  if (x >= w || y >= h) return;
  uchar4 p = *reinterpret_cast<const uchar4*>(src + (size_t)y * sp + (size_t)x * 4);
  dst[(size_t)y * dp + x] = (uint8_t)((29u * p.x + 150u * p.y + 77u * p.z) >> 8);
}
__global__ void k_hash(const uint8_t* src, size_t sp, int w, int h, uint32_t* out) {
  uint32_t i  = blockIdx.x * blockDim.x + threadIdx.x;
  uint32_t hx = i * 2654435761u;
  uint32_t hy = (i ^ 0x9E3779B9u) * 2246822519u;
  int x = (int)((hx >> 8) % (uint32_t)w);
  int y = (int)((hy >> 8) % (uint32_t)h);
  uchar4 p = *reinterpret_cast<const uchar4*>(src + (size_t)y * sp + (size_t)x * 4);
  atomicAdd(out, ((uint32_t)p.x | ((uint32_t)p.y << 8) | ((uint32_t)p.z << 16)) * (i | 1u));
}
__device__ __forceinline__ float4 mix4(float4 a, float4 b, float t) {
  return make_float4(a.x + (b.x - a.x) * t, a.y + (b.y - a.y) * t,
                     a.z + (b.z - a.z) * t, a.w + (b.w - a.w) * t);
}
__device__ __forceinline__ float4 px(const uint8_t* base, size_t pitch, int x, int y, int w, int h) {
  x = min(max(x, 0), w - 1);
  y = min(max(y, 0), h - 1);
  uchar4 p = *reinterpret_cast<const uchar4*>(base + (size_t)y * pitch + (size_t)x * 4);
  return make_float4(p.x, p.y, p.z, p.w);
}
__device__ __forceinline__ float4 bilinear(const uint8_t* base, size_t pitch, float fx, float fy, int w, int h) {
  float x0f = floorf(fx), y0f = floorf(fy);
  int x0 = (int)x0f, y0 = (int)y0f;
  float tx = fx - x0f, ty = fy - y0f;
  float4 top = mix4(px(base, pitch, x0, y0, w, h), px(base, pitch, x0 + 1, y0, w, h), tx);
  float4 bot = mix4(px(base, pitch, x0, y0 + 1, w, h), px(base, pitch, x0 + 1, y0 + 1, w, h), tx);
  return mix4(top, bot, ty);
}
__device__ __forceinline__ float2 flowAt(const uint8_t* flow, size_t pitch, int gx, int gy, int fw, int fh) {
  gx = min(max(gx, 0), fw - 1);
  gy = min(max(gy, 0), fh - 1);
  short2 v = *reinterpret_cast<const short2*>(flow + (size_t)gy * pitch + (size_t)gx * 4);
  return make_float2((float)v.x, (float)v.y);
}
__global__ void k_extrap(const uint8_t* cur, size_t cp, const uint8_t* flow, size_t fp, int fw, int fh,
                         uint8_t* dst, size_t dp, int w, int h, float alpha, float flowSign, float maxDisp) {
  int x = blockIdx.x * blockDim.x + threadIdx.x;
  int y = blockIdx.y * blockDim.y + threadIdx.y;
  if (x >= w || y >= h) return;
  float gx = (x + 0.5f) / kGrid - 0.5f, gy = (y + 0.5f) / kGrid - 0.5f;
  int gx0 = (int)floorf(gx), gy0 = (int)floorf(gy);
  float tx = gx - gx0, ty = gy - gy0;
  float2 a = flowAt(flow, fp, gx0, gy0, fw, fh);
  float2 b = flowAt(flow, fp, gx0 + 1, gy0, fw, fh);
  float2 c = flowAt(flow, fp, gx0, gy0 + 1, fw, fh);
  float2 d = flowAt(flow, fp, gx0 + 1, gy0 + 1, fw, fh);
  float vx = (a.x * (1 - tx) + b.x * tx) * (1 - ty) + (c.x * (1 - tx) + d.x * tx) * ty;
  float vy = (a.y * (1 - tx) + b.y * tx) * (1 - ty) + (c.y * (1 - tx) + d.y * tx) * ty;
  float s = alpha * flowSign * (1.0f / 32.0f);
  vx *= s; vy *= s;
  float m = sqrtf(vx * vx + vy * vy);
  if (m > maxDisp) { float k = maxDisp / m; vx *= k; vy *= k; }
  float4 o = bilinear(cur, cp, (float)x + vx, (float)y + vy, w, h);
  *reinterpret_cast<uchar4*>(dst + (size_t)y * dp + (size_t)x * 4) =
      make_uchar4((uint8_t)(o.x + 0.5f), (uint8_t)(o.y + 0.5f), (uint8_t)(o.z + 0.5f), 255);
}
void launchBgraToGray(const uint8_t* src, size_t sp, uint8_t* dst, size_t dp, int w, int h, cudaStream_t s) {
  dim3 b(16, 16), g((w + 15) / 16, (h + 15) / 16);
  k_gray<<<g, b, 0, s>>>(src, sp, dst, dp, w, h);
}
void launchSampleHash(const uint8_t* src, size_t sp, int w, int h, uint32_t* out, cudaStream_t s) {
  k_hash<<<64, 256, 0, s>>>(src, sp, w, h, out);
}
void launchExtrapolate(const uint8_t* cur, size_t cp, const uint8_t* flow, size_t fp, int fw, int fh,
                       uint8_t* dst, size_t dp, int w, int h, float alpha, float flowSign, float maxDisp, cudaStream_t s) {
  dim3 b(16, 16), g((w + 15) / 16, (h + 15) / 16);
  k_extrap<<<g, b, 0, s>>>(cur, cp, flow, fp, fw, fh, dst, dp, w, h, alpha, flowSign, maxDisp);
}
