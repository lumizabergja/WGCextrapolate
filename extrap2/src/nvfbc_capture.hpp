#pragma once
#include "common.hpp"
#include "NvFBC/nvFBC.h"
#include "NvFBC/nvFBCCuda.h"
#include <type_traits>
#include <d3d9.h>
#include <cudaD3D9.h>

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
    // The SDK supports a caller-owned CUDA context paired with a valid
    // Direct3D9 device. Use an independent, hidden window and the selected
    // display adapter; this device is not used to present or capture pixels.
    HRESULT hr = Direct3DCreate9Ex(D3D_SDK_VERSION, &d3d_);
    if (FAILED(hr)) {
      err = "Direct3DCreate9Ex failed: " + std::to_string((unsigned long)hr); return false;
    }
    if (outputId < 0 || static_cast<UINT>(outputId) >= d3d_->GetAdapterCount()) {
      err = "Invalid Direct3D adapter index"; return false;
    }
    D3DDISPLAYMODE dm{};
    hr = d3d_->GetAdapterDisplayMode(static_cast<UINT>(outputId), &dm);
    if (FAILED(hr)) { err = "GetAdapterDisplayMode failed: " + std::to_string((unsigned long)hr); return false; }
    window_ = CreateWindowExW(WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE, L"STATIC", L"NvFBC device", WS_POPUP,
                              0, 0, 16, 16, nullptr, nullptr, GetModuleHandleW(nullptr), nullptr);
    if (!window_) { err = "Could not create hidden D3D9 device window"; return false; }
    D3DPRESENT_PARAMETERS pp{};
    pp.Windowed = TRUE;
    pp.SwapEffect = D3DSWAPEFFECT_DISCARD;
    pp.hDeviceWindow = window_;
    pp.BackBufferWidth = 16;
    pp.BackBufferHeight = 16;
    pp.BackBufferFormat = dm.Format;
    pp.PresentationInterval = D3DPRESENT_INTERVAL_IMMEDIATE;
    hr = d3d_->CreateDeviceEx(static_cast<UINT>(outputId), D3DDEVTYPE_HAL, window_,
                             D3DCREATE_HARDWARE_VERTEXPROCESSING | D3DCREATE_MULTITHREADED |
                             D3DCREATE_FPU_PRESERVE, &pp, nullptr, &device_);
    if (FAILED(hr)) { err = "D3D9Ex CreateDeviceEx failed: " + std::to_string((unsigned long)hr); return false; }
    CUdevice cudaDevice{};
    CUresult cr = cuD3D9CtxCreate(&ctx_, &cudaDevice, CU_CTX_SCHED_AUTO, device_);
    if (cr != CUDA_SUCCESS || !ctx_) {
      const char* name = nullptr; cuGetErrorName(cr, &name);
      err = "cuD3D9CtxCreate failed: " + std::string(name ? name : "unknown CUDA error");
      return false;
    }
    // The context belongs to this capture object and remains alive until all
    // downstream CUDA/Vulkan work and the NvFBC session have been released.
    NvFBCCreateParams cp{};
    cp.dwVersion = NVFBC_CREATE_PARAMS_VER;
    cp.dwInterfaceType = NVFBC_SHARED_CUDA;
    cp.dwAdapterIdx = static_cast<NvU32>(outputId);
    cp.pDevice = device_;
    cp.cudaCtx = ctx_;
    result = lib_.createEx(&cp);
    if (result != NVFBC_SUCCESS || !cp.pNvFBC) {
      err = "NvFBC CUDA CreateEx failed: " + std::to_string((int)result) +
            " (adapter " + std::to_string(outputId) + ", capture possible=" +
            std::to_string(status.bIsCapturePossible) + ", driver API=" +
            std::to_string(status.dwNvFBCVersion) + ")"; return false;
    }
    fbc_ = static_cast<NvFBCCuda*>(cp.pNvFBC);
    if (cuCtxSetCurrent(ctx_) != CUDA_SUCCESS) {
      err = "Could not restore caller-owned D3D9 CUDA context"; return false;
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
    if (ctx_) cuCtxSetCurrent(ctx_);
    if (buf_) { cudaFree(buf_); buf_ = nullptr; }
    if (fbc_) { fbc_->NvFBCCudaRelease(); fbc_ = nullptr; }
    if (ctx_) { cuCtxDestroy(ctx_); ctx_ = nullptr; }
    if (device_) { device_->Release(); device_ = nullptr; }
    if (d3d_) { d3d_->Release(); d3d_ = nullptr; }
    if (window_) { DestroyWindow(window_); window_ = nullptr; }
  }

 private:
  NvfbcSystemLibrary lib_;
  NvFBCCuda* fbc_ = nullptr;
  CUcontext ctx_ = nullptr;
  IDirect3D9Ex* d3d_ = nullptr;
  IDirect3DDevice9Ex* device_ = nullptr;
  HWND window_ = nullptr;
  void* buf_ = nullptr;
  size_t bytes_ = 0;
  int w_ = 0, h_ = 0;
};
