#pragma once
#include <cuda_runtime.h>
#include <cstdint>
void launchBgraToGray(const uint8_t* src, size_t srcPitch, uint8_t* dst, size_t dstPitch,
                      int w, int h, cudaStream_t s);
void launchSampleHash(const uint8_t* src, size_t srcPitch, int w, int h, uint32_t* d_out, cudaStream_t s);
void launchExtrapolate(const uint8_t* cur, size_t curPitch,
                       const uint8_t* flow, size_t flowPitch, int fw, int fh,
                       uint8_t* dst, size_t dstPitch, int w, int h,
                       float alpha, float flowSign, float maxDisp, cudaStream_t s);
