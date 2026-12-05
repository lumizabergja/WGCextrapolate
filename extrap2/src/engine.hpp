#pragma once
#include "common.hpp"
#include "kernels.h"
#include "nvfbc_capture.hpp"
#include "ofa.hpp"
#include "vk_present.hpp"
#include "winutil.hpp"
#include <algorithm>
#include <mutex>
#include <thread>

class Engine {
 public:
  Stats stats;
  std::atomic<bool> restartRequested{false};
  Engine() { evt_ = CreateEventW(nullptr, FALSE, FALSE, nullptr); }
  ~Engine() { stop(); if (evt_) CloseHandle(evt_); }
  bool running() const { return running_; }
  bool ready() const { return capReady_ && renReady_; }
  bool finished() const { return capDone_ && renDone_; }
  void requestStop() {
    running_ = false;
    if (evt_) SetEvent(evt_);
    if (overlay_) ShowWindowAsync(overlay_, SW_HIDE);
  }
  bool reap() {
    if (!finished()) return false;
    stop();
    return true;
  }
  std::string error() { std::lock_guard<std::mutex> g(errMx_); return err_; }

  bool start(HWND overlay, const Settings& s, std::string& err) {
    if (!reap()) { err = "Previous session is still stopping"; return false; }
    cfg_ = s; overlay_ = overlay;
    { std::lock_guard<std::mutex> g(errMx_); err_.clear(); }
    target_ = findWindowForPid(s.pid);
    if (!target_) { err = "No visible window found for that PID"; return false; }
    Geo g;
    if (!computeGeo(target_, g)) { err = "Target window is minimised, too small, or off-screen"; return false; }
    geo_ = g;
    w_ = g.rect.right - g.rect.left;
    h_ = g.rect.bottom - g.rect.top;
    x_ = g.rect.left - g.monOrigin.x;
    y_ = g.rect.top - g.monOrigin.y;
    restartRequested = false; capReady_ = renReady_ = false; running_ = true;
    latest_ = reading_ = -1; seq_ = 0; captureContext_ = nullptr;
    // Resize on the owning UI thread before Vulkan creates the surface.
    SetWindowPos(overlay_, HWND_TOPMOST, geo_.rect.left, geo_.rect.top, w_, h_, SWP_NOACTIVATE);
    capDone_ = renDone_ = false;
    try {
      cap_ = std::thread([this] { captureLoop(); capDone_ = true; });
    } catch (...) {
      capDone_ = renDone_ = true; running_ = false;
      err = "Could not create capture thread"; return false;
    }
    try {
      ren_ = std::thread([this] { renderLoop(); renDone_ = true; });
    } catch (...) {
      renDone_ = true; requestStop();
      err = "Could not create presenter thread"; return false;
    }
    return true;
  }
  void stop() {
    requestStop();
    if (cap_.joinable()) cap_.join();
    if (ren_.joinable()) ren_.join();
    if (overlay_) ShowWindow(overlay_, SW_HIDE);
  }

 private:
  static constexpr float kFlowSign = 1.0f;
  void fail(const std::string& m) {
    { std::lock_guard<std::mutex> g(errMx_); if (err_.empty()) err_ = m; }
    running_ = false;
    if (evt_) SetEvent(evt_);
  }
  int freeSlot() {
    std::lock_guard<std::mutex> g(mx_);
    for (int i = 0; i < 3; ++i) if (i != latest_ && i != reading_) return i;
    return 0;
  }
  void publish(int s, double t) {
    { std::lock_guard<std::mutex> g(mx_); latest_ = s; tLatest_ = t; ++seq_; }
    SetEvent(evt_);
  }
  bool take(uint64_t& lastSeq, int& s, double& t) {
    std::lock_guard<std::mutex> g(mx_);
    if (seq_ == lastSeq) return false;
    lastSeq = seq_; s = reading_ = latest_; t = tLatest_;
    return true;
  }
  void release() { std::lock_guard<std::mutex> g(mx_); reading_ = -1; }

  void captureLoop() {
    NvfbcCapture fbc;
    CaptureContextScope captureBinding;
    cudaStream_t st = nullptr;
    uint32_t* dHash = nullptr; uint32_t* hHash = nullptr;
    try {
      CU_CHECK(cuInit(0));
      std::string e;
      if (!fbc.open(cfg_.pid, cfg_.outputId, w_, h_, e)) throw std::runtime_error(e);
      captureBinding.push(fbc.context());
      captureContext_ = fbc.context();
      CUDA_CHECK(cudaStreamCreateWithFlags(&st, cudaStreamNonBlocking));
      CUDA_CHECK(cudaMalloc(&dHash, 4));
      CUDA_CHECK(cudaMallocHost(&hHash, 4));
      for (auto& p : slot_) CUDA_CHECK(cudaMalloc(&p, size_t(w_) * 4 * h_));
      capReady_ = true;
      uint32_t last = 0; bool have = false;
      while (running_) {
        const uint8_t* src = nullptr; size_t pitch = 0;
        if (!fbc.grab(x_, y_, src, pitch)) continue;
        CUDA_CHECK(cudaMemsetAsync(dHash, 0, 4, st));
        launchSampleHash(src, pitch, w_, h_, dHash, st);
        CUDA_CHECK(cudaMemcpyAsync(hHash, dHash, 4, cudaMemcpyDeviceToHost, st));
        CUDA_CHECK(cudaStreamSynchronize(st));
        if (have && *hHash == last) continue;
        last = *hHash; have = true;
        int s = freeSlot();
        CUDA_CHECK(cudaMemcpy2DAsync(slot_[s], size_t(w_) * 4, src, pitch, size_t(w_) * 4, h_,
                                     cudaMemcpyDeviceToDevice, st));
        CUDA_CHECK(cudaStreamSynchronize(st));
        publish(s, nowMs());
      }
    } catch (const std::exception& ex) { fail(std::string("capture: ") + ex.what()); }
    // Keep the session and its context alive until the consumer has destroyed
    // its CUDA and Vulkan resources. No GPU allocation is freed on the UI thread.
    while (!renDone_) Sleep(1);
    if (captureContext_) {
      if (st) cudaStreamSynchronize(st);
      if (hHash) cudaFreeHost(hHash);
      if (dHash) cudaFree(dHash);
      for (auto& p : slot_) { if (p) { cudaFree(p); p = nullptr; } }
      if (st) cudaStreamDestroy(st);
    }
    captureBinding.reset();
    fbc.close();
  }
  void renderLoop() {
    try {
      while (running_ && !capReady_) Sleep(1);
      if (!running_) return;
      CaptureContextScope renderBinding;
      renderBinding.push(captureContext_);
      CUdevice device = 0;
      CU_CHECK(cuCtxGetDevice(&device));
      struct RenderStream {
        cudaStream_t handle = nullptr;
        ~RenderStream() { if (handle) { cudaStreamSynchronize(handle); cudaStreamDestroy(handle); } }
      } stream;
      CUDA_CHECK(cudaStreamCreateWithFlags(&stream.handle, cudaStreamNonBlocking));
      cudaStream_t rs = stream.handle;
      cudaDeviceProp prop;
      CUDA_CHECK(cudaGetDeviceProperties(&prop, device));
      const size_t pitch = size_t(w_) * 4;
      DevBuf dCur, dGray;
      size_t grayPitch = 0;
      CUDA_CHECK(cudaMalloc(&dCur.p, pitch * h_));
      CUDA_CHECK(cudaMallocPitch(&dGray.p, &grayPitch, (size_t)w_, (size_t)h_));
      OfaFlow ofa;
      ofa.init(rs, w_, h_);
      if (!running_) return;
      VkPresenter vk;
      vk.init(overlay_, w_, h_, reinterpret_cast<const uint8_t*>(prop.uuid.bytes));
      if (!running_) return;
      renReady_ = true;
      const int k = std::max(2, std::min(6, cfg_.multiplier));
      uint64_t lastSeq = 0;
      double lastCap = 0, interval = 16.7, tBase = 0;
      int nextJ = k;
      double winStart = nowMs(), watch = winStart;
      int realCount = 0, outCount = 0;
      float ofaAvg = 0, genAvg = 0;
      RECT shown = geo_.rect;
      while (running_) {
        const double now = nowMs();
        int s; double tCap;
        if (take(lastSeq, s, tCap)) {
          if (lastCap > 0) {
            double dt = tCap - lastCap;
            if (dt > 1.0 && dt < 250.0) interval = interval * 0.8 + dt * 0.2;
          }
          lastCap = tCap;
          CUDA_CHECK(cudaMemcpy2DAsync(dCur.p, pitch, slot_[s], pitch, pitch, h_, cudaMemcpyDeviceToDevice, rs));
          CUDA_CHECK(cudaMemcpy2DAsync(vk.cudaPtr(), pitch, slot_[s], pitch, pitch, h_, cudaMemcpyDeviceToDevice, rs));
          CUDA_CHECK(cudaStreamSynchronize(rs));
          release();
          if (!vk.present()) { restartRequested = true; break; }
          ++realCount; ++outCount;
          double t0 = nowMs();
          launchBgraToGray(dCur.p, pitch, dGray.p, grayPitch, w_, h_, rs);
          bool ok = ofa.submit(dGray.p, grayPitch);
          ofaAvg = ofaAvg * 0.9f + float(nowMs() - t0) * 0.1f;
          tBase = tCap;
          nextJ = ok ? 1 : k;
        } else if (nextJ < k) {
          double due = tBase + nextJ * interval / k;
          double rem = due - now;
          if (rem <= 0.2) {
            double alpha = std::min(1.5, double(nextJ) / k + cfg_.leadMs / interval);
            double g0 = nowMs();
            launchExtrapolate(dCur.p, pitch, ofa.flow(), ofa.pitch(), ofa.fw, ofa.fh,
                              vk.cudaPtr(), pitch, w_, h_, (float)alpha, kFlowSign,
                              0.08f * (float)std::max(w_, h_), rs);
            CUDA_CHECK(cudaStreamSynchronize(rs));
            if (!vk.present()) { restartRequested = true; break; }
            genAvg = genAvg * 0.9f + float(nowMs() - g0) * 0.1f;
            ++outCount; ++nextJ;
          } else if (rem > 1.5) {
            WaitForSingleObject(evt_, (DWORD)(rem - 1.0));
          } else {
            YieldProcessor();
          }
        } else {
          WaitForSingleObject(evt_, 20);
        }
        if (now - watch > 300) {
          watch = now;
          double el = (now - winStart) / 1000.0;
          if (el >= 1.0) {
            stats.realFps = float(realCount / el); stats.outFps = float(outCount / el);
            stats.ofaMs = ofaAvg; stats.genMs = genAvg;
            realCount = outCount = 0; winStart = now;
          }
          Geo g;
          if (!computeGeo(target_, g) || (g.rect.right - g.rect.left) != w_ || (g.rect.bottom - g.rect.top) != h_ ||
              g.mon != geo_.mon) {
            restartRequested = true;
            break;
          }
          x_ = g.rect.left - g.monOrigin.x;
          y_ = g.rect.top - g.monOrigin.y;
          if (g.rect.left != shown.left || g.rect.top != shown.top) {
            SetWindowPos(overlay_, HWND_TOPMOST, g.rect.left, g.rect.top, 0, 0, SWP_NOSIZE | SWP_NOACTIVATE | SWP_ASYNCWINDOWPOS);
            shown = g.rect;
          }
        }
      }
      running_ = false;
      SetEvent(evt_);
      CUDA_CHECK(cudaStreamSynchronize(rs));
    } catch (const std::exception& ex) { fail(std::string("render: ") + ex.what()); }
  }

  Settings cfg_;
  HWND overlay_ = nullptr, target_ = nullptr;
  Geo geo_;
  int w_ = 0, h_ = 0;
  std::atomic<int> x_{0}, y_{0};
  std::atomic<bool> running_{false}, capReady_{false}, renReady_{false};
  CUcontext captureContext_ = nullptr;
  std::atomic<bool> capDone_{true}, renDone_{true};
  std::thread cap_, ren_;
  HANDLE evt_ = nullptr;
  std::mutex mx_, errMx_;
  std::string err_;
  uint8_t* slot_[3] = {nullptr, nullptr, nullptr};
  int latest_ = -1, reading_ = -1;
  uint64_t seq_ = 0;
  double tLatest_ = 0;
};
