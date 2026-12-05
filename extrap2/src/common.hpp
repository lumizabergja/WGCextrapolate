#pragma once
#define NOMINMAX
#include <windows.h>
#include <cuda.h>
#include <cuda_runtime.h>
#include <atomic>
#include <chrono>
#include <cstdint>
#include <stdexcept>
#include <string>

#define CUDA_CHECK(x) do { cudaError_t e_ = (x); if (e_ != cudaSuccess) \
  throw std::runtime_error(std::string(#x " -> ") + cudaGetErrorString(e_)); } while (0)
#define CU_CHECK(x) do { CUresult r_ = (x); if (r_ != CUDA_SUCCESS) { const char* s_ = nullptr; \
  cuGetErrorString(r_, &s_); throw std::runtime_error(std::string(#x " -> ") + (s_ ? s_ : "?")); } } while (0)

inline double nowMs() {
  using namespace std::chrono;
  return duration<double, std::milli>(steady_clock::now().time_since_epoch()).count();
}
struct Settings {
  DWORD pid = 0;
  int multiplier = 2;
  float leadMs = 0.f;
  int outputId = 0;
};
struct Stats {
  std::atomic<float> realFps{0}, outFps{0}, ofaMs{0}, genMs{0};
};
struct DevBuf {
  uint8_t* p = nullptr;
  ~DevBuf() { if (p) cudaFree(p); }
};
