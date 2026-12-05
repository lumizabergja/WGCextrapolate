#pragma once
#include "common.hpp"
#include "NvFBC/nvFBC.h"
#include "NvFBC/nvFBCCuda.h"
#include <type_traits>
#include <cstddef>

static_assert(NVFBC_DLL_VERSION == 0x70, "Expected Windows NvFBC 7.x API");
static_assert(NVFBC_SHARED_CUDA == 0x1007, "Expected CUDA v3 interface ID");
static_assert(std::is_same_v<NvFBCCuda, INvFBCCuda_v3>, "Expected CUDA v3 ABI");

// Scope CUDA context binding to the thread performing the GPU work.
class CaptureContextScope {
 public:
  CaptureContextScope() = default;
  CaptureContextScope(const CaptureContextScope&) = delete;
  CaptureContextScope& operator=(const CaptureContextScope&) = delete;
  ~CaptureContextScope() { reset(); }
  void push(CUcontext ctx) {
    if (active_) throw std::runtime_error("Capture context already bound");
    if (!ctx) throw std::runtime_error("Missing NvFBC CUDA context");
    CU_CHECK(cuCtxPushCurrent(ctx));
    active_ = true;
  }
  void reset() noexcept {
    if (active_) {
      CUcontext popped = nullptr;
      cuCtxPopCurrent(&popped);
      active_ = false;
    }
  }
 private:
  bool active_ = false;
};

// Load only the documented entry points from the installed system driver.
// No authorization payload, driver modifications or automatic enable operation.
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

  bool open(DWORD pid, int outputId, int cropW, int cropH, std::string& err) {
    if (!pid || cropW <= 0 || cropH <= 0) { err = "Invalid capture target"; return false; }
    pid_ = pid; w_ = cropW; h_ = cropH;
    if (!lib_.load()) { err = "NvFBC64.dll or SDK exports could not be loaded"; return false; }
    // Match the PID-aware status request in the older V133 backend.
    // This layout is not documented in the public SDK headers.
    struct PidStatus { DWORD version, reserved0[2], flags, reserved[44]; };
    static_assert(sizeof(PidStatus) == 0xC0);
    static_assert(sizeof(NvFBCStatusEx) == 512);
    PidStatus pidStatus{};
    pidStatus.version = NVFBC_STRUCT_VERSION(PidStatus, 1);
    NvFBCStatusEx status{};
    status.dwVersion = NVFBC_STATUS_VER;
    status.dwAdapterIdx = static_cast<NvU32>(outputId);
    status.pPrivateData = &pidStatus;
    status.dwPrivateDataSize = sizeof(pidStatus);
    auto result = lib_.getStatus(&status);
    if (result != NVFBC_SUCCESS) {
      err = "NvFBC PID GetStatusEx failed: " + std::to_string((int)result); return false;
    }
    if (!status.bIsCapturePossible) {
      err = "NvFBC capture unavailable on adapter " + std::to_string(outputId) +
            " (reported API " + std::to_string(status.dwNvFBCVersion) + ")"; return false;
    }
    if (status.bCurrentlyCapturing) {
      err = "NvFBC reports an active capture session on adapter " + std::to_string(outputId) +
            "; close other capture applications before starting"; return false;
    }
    // PID selection layout from the existing capture implementation.
    // This extension is not described by the public 0x70 header.
    // Supply only the selected PID; leave authorization/private compatibility
    // data unset. The installed driver must accept the request itself.
    struct PidSelection { DWORD version, enable, pid, reserved[47]; };
    static_assert(sizeof(PidSelection) == 200);
    static_assert(sizeof(NvFBCCreateParams) == 512);
    static_assert(sizeof(NVFBC_CUDA_SETUP_PARAMS) == 512);
    static_assert(sizeof(NVFBC_CUDA_GRAB_FRAME_PARAMS) == 512);
    static_assert(sizeof(NvFBCFrameGrabInfo) == 108);
    PidSelection selection{};
    selection.version = NVFBC_STRUCT_VERSION(PidSelection, 1);
    selection.enable = 1;
    selection.pid = pid_;
    NvFBCCreateParams cp{};
    cp.dwVersion = NVFBC_CREATE_PARAMS_VER;
    cp.dwInterfaceType = NVFBC_SHARED_CUDA;
    cp.dwAdapterIdx = static_cast<NvU32>(outputId);
    cp.pPrivateData2 = &selection;
    cp.dwPrivateData2Size = sizeof(selection);
    result = lib_.createEx(&cp);
    if (result != NVFBC_SUCCESS || !cp.pNvFBC) {
      err = "NvFBC CUDA CreateEx failed: " + std::to_string((int)result) +
            " (adapter " + std::to_string(outputId) + ", capture possible=" +
            std::to_string(status.bIsCapturePossible) + ", driver API=" +
            std::to_string(status.dwNvFBCVersion) + ", PID=" + std::to_string(pid_) + ", CUDA PID session rejected)"; return false;
    }
    fbc_ = static_cast<NvFBCCuda*>(cp.pNvFBC);
    if (cuCtxGetCurrent(&ctx_) != CUDA_SUCCESS || !ctx_) {
      err = "NvFBC session did not supply a current CUDA context"; return false;
    }
    // Detach the context created by the driver, then explicitly bind it
    // for setup, as in the older backend's Push/Pop lifecycle.
    CUcontext detached = nullptr;
    if (cuCtxPopCurrent(&detached) != CUDA_SUCCESS || detached != ctx_) {
      err = "Could not detach NvFBC CUDA context"; return false;
    }
    CaptureContextScope setupContext;
    setupContext.push(ctx_);
    NvU32 maxBytes = 0;
    result = fbc_->NvFBCCudaGetMaxBufferSize(&maxBytes);
    if (result != NVFBC_SUCCESS || !maxBytes) {
      err = "NvFBC GetMaxBufferSize failed: " + std::to_string((int)result); return false;
    }
    bytes_ = maxBytes;
    if (cudaMalloc(&buf_, bytes_) != cudaSuccess) {
      err = "cudaMalloc for NvFBC buffer failed"; return false;
    }
    NVFBC_CUDA_SETUP_PARAMS sp{};
    sp.dwVersion = NVFBC_CUDA_SETUP_PARAMS_VER;
    sp.eFormat = NVFBC_TOCUDA_ARGB;
    sp.bHDRRequest = 0;
    result = fbc_->NvFBCCudaSetup(&sp);
    if (result != NVFBC_SUCCESS) {
      err = "NvFBCCudaSetup failed: " + std::to_string((int)result); return false;
    }
    return true;
  }

  CUcontext context() const { return ctx_; }

  bool grab(int cropX, int cropY, const uint8_t*& src, size_t& pitch) {
    NvFBCFrameGrabInfo info{};
    NVFBC_CUDA_GRAB_FRAME_PARAMS gp{};
    gp.dwVersion = NVFBC_CUDA_GRAB_FRAME_PARAMS_VER;
    gp.dwFlags = NVFBC_TOCUDA_WAIT_WITH_TIMEOUT;
    gp.dwWaitTime = 16;
    gp.pCUDADeviceBuffer = buf_;
    gp.pNvFBCFrameGrabInfo = &info;
    auto result = fbc_->NvFBCCudaGrabFrame(&gp);
    if (result == NVFBC_ERROR_PROTECTED_CONTENT || info.bProtectedContent)
      throw std::runtime_error("NvFBC reported protected content; capture stopped");
    if (result != NVFBC_SUCCESS || info.bMustRecreate) {
      throw std::runtime_error("NvFBC CUDA GrabFrame failed or session invalidated: " + std::to_string((int)result));
    }
    // Reject updates attributed to another process. A zero source PID is not
    // sufficient to establish provenance, but is permitted by older drivers.
    if (info.dwSourcePID && info.dwSourcePID != pid_) return false;
    if (!info.dwWidth || !info.dwHeight) return false;
    // PID-sized buffers start at (0,0); display-sized buffers require cropping.
    if (info.dwWidth == static_cast<DWORD>(w_) && info.dwHeight == static_cast<DWORD>(h_)) {
      cropX = 0; cropY = 0;
    }
    if (cropX < 0 || cropY < 0 || size_t(cropX) + w_ > info.dwWidth ||
        size_t(cropY) + h_ > info.dwHeight) return false;
    if (info.dwBufferWidth && info.dwBufferWidth < info.dwWidth)
      throw std::runtime_error("NvFBC invalid buffer pitch");
    pitch = size_t(info.dwBufferWidth ? info.dwBufferWidth : info.dwWidth) * 4;
    size_t offset = size_t(cropY) * pitch + size_t(cropX) * 4;
    if (offset + size_t(h_ - 1) * pitch + size_t(w_) * 4 > bytes_) return false;
    src = static_cast<const uint8_t*>(buf_) + offset;
    return true;
  }

  void close() noexcept {
    // Free allocations under the session context before releasing its owner.
    if (buf_ && ctx_) {
      if (cuCtxPushCurrent(ctx_) == CUDA_SUCCESS) {
        cudaFree(buf_);
        CUcontext popped = nullptr;
        cuCtxPopCurrent(&popped);
      }
      buf_ = nullptr;
    }
    if (fbc_) { fbc_->NvFBCCudaRelease(); fbc_ = nullptr; }
    ctx_ = nullptr;
  }

 private:
  NvfbcSystemLibrary lib_;
  NvFBCCuda* fbc_ = nullptr;
  CUcontext ctx_ = nullptr;
  void* buf_ = nullptr;
  size_t bytes_ = 0;
  DWORD pid_ = 0;
  int w_ = 0, h_ = 0;
};
