#pragma once
#include "common.hpp"
#include "nvOpticalFlowCuda.h"
typedef NV_OF_STATUS (NVOFAPI *PFN_NvOFCreateInstanceCuda)(uint32_t apiVer, NV_OF_CUDA_API_FUNCTION_LIST* fn);
class OfaFlow {
 public:
  int fw = 0, fh = 0;
  ~OfaFlow() { destroy(); }

  void init(CUstream stream, int w, int h) {
    w_ = w; h_ = h; stream_ = stream;
    fw = (w + kGrid - 1) / kGrid;
    fh = (h + kGrid - 1) / kGrid;

    lib_ = LoadLibraryW(L"nvofapi64.dll");
    if (!lib_) throw std::runtime_error("nvofapi64.dll not found (needs a Turing-or-newer GPU and a current driver)");
    auto create = (PFN_NvOFCreateInstanceCuda)GetProcAddress(lib_, "NvOFAPICreateInstanceCuda");
    if (!create) throw std::runtime_error("NvOFAPICreateInstanceCuda not exported by nvofapi64.dll");

    CUcontext ctx = nullptr;
    CU_CHECK(cuCtxGetCurrent(&ctx));
    ck(create(NV_OF_API_VERSION, &f_), "NvOFAPICreateInstanceCuda");
    ck(f_.nvCreateOpticalFlowCuda(ctx, &h_of_), "nvCreateOpticalFlowCuda");

    NV_OF_INIT_PARAMS p{};
    p.width = (uint32_t)w;
    p.height = (uint32_t)h;
    p.outGridSize = NV_OF_OUTPUT_VECTOR_GRID_SIZE_4;
    p.hintGridSize = NV_OF_HINT_VECTOR_GRID_SIZE_UNDEFINED;
    p.mode = NV_OF_MODE_OPTICALFLOW;
    p.perfLevel = NV_OF_PERF_LEVEL_FAST;
    p.enableExternalHints = NV_OF_FALSE;
    p.enableOutputCost = NV_OF_FALSE;
    p.enableRoi = NV_OF_FALSE;
    ck(f_.nvOFInit(h_of_, &p), "nvOFInit (resolution/grid not supported on this GPU?)");
    ck(f_.nvOFSetIOCudaStreams(h_of_, stream_, stream_), "nvOFSetIOCudaStreams");

    NV_OF_BUFFER_DESCRIPTOR d{};
    d.width = (uint32_t)w; d.height = (uint32_t)h;
    d.bufferUsage = NV_OF_BUFFER_USAGE_INPUT;
    d.bufferFormat = NV_OF_BUFFER_FORMAT_GRAYSCALE8;
    for (int i = 0; i < 2; ++i) {
      ck(f_.nvOFCreateGPUBufferCuda(h_of_, &d, NV_OF_CUDA_BUFFER_TYPE_CUARRAY, &in_[i]), "create input buffer");
      inArr_[i] = f_.nvOFGPUBufferGetCUarray(in_[i]);
    }

    d.width = (uint32_t)fw; d.height = (uint32_t)fh;
    d.bufferUsage = NV_OF_BUFFER_USAGE_OUTPUT;
    d.bufferFormat = NV_OF_BUFFER_FORMAT_SHORT2;
    ck(f_.nvOFCreateGPUBufferCuda(h_of_, &d, NV_OF_CUDA_BUFFER_TYPE_CUDEVICEPTR, &out_), "create flow buffer");
    outPtr_ = f_.nvOFGPUBufferGetCUdeviceptr(out_);
    NV_OF_CUDA_BUFFER_STRIDE_INFO si{};
    ck(f_.nvOFGPUBufferGetStrideInfo(out_, &si), "stride info");
    outPitch_ = si.strideInfo[0].strideYInBytes;
  }

  bool submit(const uint8_t* dGray, size_t grayPitch) {
    CUDA_MEMCPY2D c{};
    c.srcMemoryType = CU_MEMORYTYPE_DEVICE;
    c.srcDevice = (CUdeviceptr)(uintptr_t)dGray;
    c.srcPitch = grayPitch;
    c.dstMemoryType = CU_MEMORYTYPE_ARRAY;
    c.dstArray = inArr_[cur_];
    c.WidthInBytes = (size_t)w_;
    c.Height = (size_t)h_;
    CU_CHECK(cuMemcpy2DAsync(&c, stream_));

    bool ok = false;
    if (havePrev_) {
      NV_OF_EXECUTE_INPUT_PARAMS in{};
      NV_OF_EXECUTE_OUTPUT_PARAMS out{};
      in.inputFrame = in_[cur_];
      in.referenceFrame = in_[cur_ ^ 1];
      out.outputBuffer = out_;
      ck(f_.nvOFExecute(h_of_, &in, &out), "nvOFExecuteCuda");
      ok = true;
    }
    CU_CHECK(cuStreamSynchronize(stream_));
    havePrev_ = true;
    cur_ ^= 1;
    return ok;
  }

  const uint8_t* flow() const { return reinterpret_cast<const uint8_t*>((uintptr_t)outPtr_); }
  size_t pitch() const { return outPitch_; }

 private:
  static constexpr int kGrid = 4;
  static void ck(NV_OF_STATUS s, const char* what) {
    if (s != NV_OF_SUCCESS) throw std::runtime_error(std::string(what) + " failed, NV_OF_STATUS=" + std::to_string((int)s));
  }
  void destroy() {
    if (h_of_) {
      for (auto& b : in_) if (b) f_.nvOFDestroyGPUBufferCuda(b);
      if (out_) f_.nvOFDestroyGPUBufferCuda(out_);
      f_.nvOFDestroy(h_of_);
      h_of_ = nullptr; out_ = nullptr; in_[0] = in_[1] = nullptr;
    }
    if (lib_) { FreeLibrary(lib_); lib_ = nullptr; }
  }
  HMODULE lib_ = nullptr;
  NV_OF_CUDA_API_FUNCTION_LIST f_{};
  NvOFHandle h_of_ = nullptr;
  NvOFGPUBufferHandle in_[2]{}, out_ = nullptr;
  CUarray inArr_[2]{};
  CUdeviceptr outPtr_ = 0;
  size_t outPitch_ = 0;
  CUstream stream_ = nullptr;
  int w_ = 0, h_ = 0, cur_ = 0;
  bool havePrev_ = false;
};
