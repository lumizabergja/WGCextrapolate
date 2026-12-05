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
    status_ = reinterpret_cast<NvFBC_GetStatusExFunctionType>(GetProcAddress(module_, "NvFBC_GetStatusEx"));
    if (!create_ || !status_) { close(); return false; }
    return true;
  }
  NVFBCRESULT createEx(NvFBCCreateParams* params) {
    return create_ ? create_(params) : NVFBC_ERROR_INVALID_CALL;
  }
  NVFBCRESULT getStatus(NvFBCStatusEx* status) {
    return status_ ? status_(status) : NVFBC_ERROR_INVALID_CALL;
  }
  void close() {
    status_ = nullptr;
    create_ = nullptr;
    if (module_) { FreeLibrary(module_); module_ = nullptr; }
  }
 private:
  HMODULE module_ = nullptr;
  NvFBC_CreateFunctionExType create_ = nullptr;
  NvFBC_GetStatusExFunctionType status_ = nullptr;
};

class NvfbcCapture {
 public:
  ~NvfbcCapture() { close(); }

  bool open(int outputId, int cropW, int cropH, std::string& err) {
    w_ = cropW; h_ = cropH;
    if (!lib_.load()) { err = "NvFBC64.dll or SDK exports could not be loaded"; return false; }
    NvFBCStatusEx status{};
    status.dwVersion = NVFBC_STATUS_VER;
    status.dwAdapterIdx = static_cast<NvU32>(outputId);
    auto result = lib_.getStatus(&status);
    if (result != NVFBC_SUCCESS) {
      err = "NvFBC GetStatusEx failed: " + std::to_string((int)result); return false;
    }
    if (!status.bIsCapturePossible) {
      err = "NvFBC capture unavailable on adapter " + std::to_string(outputId) +
            " (reported API " + std::to_string(status.dwNvFBCVersion) + ")"; return false;
    }
    if (status.bCurrentlyCapturing) {
      err = "NvFBC reports an active capture session on adapter " + std::to_string(outputId) +
            "; close other capture applications before starting"; return false;
    }
    // CUDA-only SDK session: no Direct3D device or externally supplied context.
    // The driver creates the CUDA context; the renderer shares that context.
    NvFBCCreateParams cp{};
    cp.dwVersion = NVFBC_CREATE_PARAMS_VER;
    cp.dwInterfaceType = NVFBC_SHARED_CUDA;
    cp.dwAdapterIdx = static_cast<NvU32>(outputId);
    result = lib_.createEx(&cp);
    if (result != NVFBC_SUCCESS || !cp.pNvFBC) {
      err = "NvFBC CUDA CreateEx failed: " + std::to_string((int)result) +
            " (adapter " + std::to_string(outputId) + ", capture possible=" +
            std::to_string(status.bIsCapturePossible) + ", driver API=" +
            std::to_string(status.dwNvFBCVersion) + ", CUDA-only session rejected)"; return false;
    }
    fbc_ = static_cast<NvFBCCuda*>(cp.pNvFBC);
    if (cuCtxGetCurrent(&ctx_) != CUDA_SUCCESS || !ctx_) {
      err = "NvFBC session did not supply a current CUDA context"; return false;
    }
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

  CUcontext context() const { return ctx_; }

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
    if (buf_) { cudaFree(buf_); buf_ = nullptr; }
    if (fbc_) { fbc_->NvFBCCudaRelease(); fbc_ = nullptr; }
    ctx_ = nullptr;
  }

 private:
  NvfbcSystemLibrary lib_;
  NvFBCCuda* fbc_ = nullptr;
  CUcontext ctx_ = nullptr;
  void* buf_ = nullptr;
  size_t bytes_ = 0;
  int w_ = 0, h_ = 0;
};
