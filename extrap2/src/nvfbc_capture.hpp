#pragma once
#include "common.hpp"
#include "NvFBC/nvFBC.h"
#include "NvFBC/nvFBCCuda.h"
#include <type_traits>

static_assert(NVFBC_DLL_VERSION == 0x70, "Expected Windows NvFBC 7.x API");
static_assert(NVFBC_SHARED_CUDA == 0x1007, "Expected CUDA v3 interface ID");
static_assert(std::is_same_v<NvFBCCuda, INvFBCCuda_v3>, "Expected CUDA v3 ABI");

// Load only the documented entry points from the installed system driver.
// No private data, driver modifications or automatic enable operation.
class NvfbcSystemLibrary {
 public:
  ~NvfbcSystemLibrary() { close(); }
  bool load() {
    close();
    module_ = LoadLibraryExW(L"NvFBC64.dll", nullptr, LOAD_LIBRARY_SEARCH_SYSTEM32);
    if (!module_) return false;
    create_ = reinterpret_cast<NvFBC_CreateFunctionExType>(GetProcAddress(module_, "NvFBC_CreateEx"));
    if (!create_) { close(); return false; }
    return true;
  }
  NVFBCRESULT createEx(NvFBCCreateParams* params) {
    return create_ ? create_(params) : NVFBC_ERROR_INVALID_CALL;
  }
  void close() {
    create_ = nullptr;
    if (module_) { FreeLibrary(module_); module_ = nullptr; }
  }
 private:
  HMODULE module_ = nullptr;
  NvFBC_CreateFunctionExType create_ = nullptr;
};

class NvfbcCapture {
 public:
  ~NvfbcCapture() { close(); }

  bool open(int outputId, int cropW, int cropH, std::string& err) {
    w_ = cropW; h_ = cropH;
    CUcontext ctx = nullptr;
    if (cuCtxGetCurrent(&ctx) != CUDA_SUCCESS || !ctx) {
      err = "No current CUDA context"; return false;
    }
    if (!lib_.load()) { err = "NvFBC64.dll could not be loaded"; return false; }
    NvFBCCreateParams cp{};
    cp.dwVersion = NVFBC_CREATE_PARAMS_VER;
    cp.dwInterfaceType = NVFBC_SHARED_CUDA;
    cp.dwInterfaceVersion = NVFBC_DLL_VERSION;
    cp.dwAdapterIdx = static_cast<NvU32>(outputId);
    cp.dwMaxDisplayWidth = static_cast<NvU32>(-1);
    cp.dwMaxDisplayHeight = static_cast<NvU32>(-1);
    // The Windows SDK requires a D3D9 device if cudaCtx is passed explicitly.
    // Use the current CUDA context, as in its CUDA desktop capture sample.
    auto result = lib_.createEx(&cp);
    cuCtxSetCurrent(ctx);
    if (result != NVFBC_SUCCESS || !cp.pNvFBC) {
      err = "NvFBC CUDA CreateEx failed: " + std::to_string((int)result); return false;
    }
    fbc_ = static_cast<NvFBCCuda*>(cp.pNvFBC);
    NVFBC_CUDA_SETUP_PARAMS sp{};
    sp.dwVersion = NVFBC_CUDA_SETUP_PARAMS_VER;
    sp.eFormat = NVFBC_TOCUDA_ARGB;
    sp.bHDRRequest = 0;
    result = fbc_->NvFBCCudaSetup(&sp);
    if (result != NVFBC_SUCCESS) {
      err = "NvFBCCudaSetup failed: " + std::to_string((int)result); return false;
    }
    NvU32 maxBytes = 0;
    result = fbc_->NvFBCCudaGetMaxBufferSize(&maxBytes);
    if (result != NVFBC_SUCCESS || !maxBytes) {
      err = "NvFBC GetMaxBufferSize failed: " + std::to_string((int)result); return false;
    }
    bytes_ = maxBytes;
    if (cudaMalloc(&buf_, bytes_) != cudaSuccess) {
      err = "cudaMalloc for NvFBC buffer failed"; return false;
    }
    return true;
  }

  bool grab(int cropX, int cropY, const uint8_t*& src, size_t& pitch) {
    NvFBCFrameGrabInfo info{};
    NVFBC_CUDA_GRAB_FRAME_PARAMS gp{};
    gp.dwVersion = NVFBC_CUDA_GRAB_FRAME_PARAMS_VER;
    gp.dwFlags = NVFBC_TOCUDA_WAIT_WITH_TIMEOUT;
    gp.dwWaitTime = 100;
    gp.pCUDADeviceBuffer = buf_;
    gp.pNvFBCFrameGrabInfo = &info;
    auto result = fbc_->NvFBCCudaGrabFrame(&gp);
    if (result == NVFBC_ERROR_PROTECTED_CONTENT || info.bProtectedContent)
      throw std::runtime_error("NvFBC reported protected content; capture stopped");
    if (result != NVFBC_SUCCESS || info.bMustRecreate) {
      throw std::runtime_error("NvFBC CUDA GrabFrame failed or session invalidated: " + std::to_string((int)result));
    }
    // This header exposes full-display ARGB CUDA capture. Crop in GPU address space.
    if (cropX < 0 || cropY < 0 || size_t(cropX) + w_ > info.dwWidth ||
        size_t(cropY) + h_ > info.dwHeight) return false;
    pitch = size_t(info.dwBufferWidth ? info.dwBufferWidth : info.dwWidth) * 4;
    size_t offset = size_t(cropY) * pitch + size_t(cropX) * 4;
    if (offset + size_t(h_ - 1) * pitch + size_t(w_) * 4 > bytes_) return false;
    src = static_cast<const uint8_t*>(buf_) + offset;
    return true;
  }

  void close() {
    if (fbc_) { fbc_->NvFBCCudaRelease(); fbc_ = nullptr; }
    if (buf_) { cudaFree(buf_); buf_ = nullptr; }
  }

 private:
  NvfbcSystemLibrary lib_;
  NvFBCCuda* fbc_ = nullptr;
  void* buf_ = nullptr;
  size_t bytes_ = 0;
  int w_ = 0, h_ = 0;
};
