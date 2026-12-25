#pragma once
#define NOMINMAX
#include <windows.h>
#include <unknwn.h>
#include <d3d11_4.h>
#include <dxgi1_5.h>
#include <d3dcompiler.h>
#include <dwmapi.h>
#include <winrt/Windows.Foundation.h>
#include <winrt/Windows.Foundation.Metadata.h>
#include <winrt/Windows.Graphics.h>
#include <winrt/Windows.Graphics.Capture.h>
#include <winrt/Windows.Graphics.DirectX.h>
#include <winrt/Windows.Graphics.DirectX.Direct3D11.h>
#include <windows.graphics.capture.interop.h>
#include <windows.graphics.directx.direct3d11.interop.h>
#include <atomic>
#include <string>
#include <thread>
#include <algorithm>
#include "weights.h"

namespace wgc = winrt::Windows::Graphics::Capture;
namespace wdx = winrt::Windows::Graphics::DirectX;
using winrt::com_ptr;
using winrt::check_hresult;

class Engine {
public:
    std::atomic<unsigned> captured{0}, presented{0};
    std::atomic<bool> overlayVisible{false}, failed{false};
    std::wstring error; // read only after failed == true

    ~Engine() { Stop(); }

    // Call on the UI thread.
    void Start(HWND target, HWND overlay, int multiplier, int targetFps = 320) {
        Stop();
        failed = false;
        captured = presented = 0;
        mult = multiplier;
        dynamicFps = std::clamp(targetFps, 30, 1000);
        overlayWnd = overlay;
        CreateDevice();
        CreatePipeline();

        auto interop = winrt::get_activation_factory<wgc::GraphicsCaptureItem, IGraphicsCaptureItemInterop>();
        check_hresult(interop->CreateForWindow(target, winrt::guid_of<wgc::GraphicsCaptureItem>(), winrt::put_abi(item)));
        size = item.Size();
        CreateSwapChain();
        CreateFrameTexture();

        frameEvent.attach(CreateEventW(nullptr, TRUE, FALSE, nullptr));
        stopEvent.attach(CreateEventW(nullptr, TRUE, FALSE, nullptr));
        timer.attach(CreateWaitableTimerExW(nullptr, nullptr, CREATE_WAITABLE_TIMER_HIGH_RESOLUTION, TIMER_ALL_ACCESS));
        if (!timer) winrt::throw_last_error();

        pool = wgc::Direct3D11CaptureFramePool::CreateFreeThreaded(
            winrtDevice, wdx::DirectXPixelFormat::B8G8R8A8UIntNormalized, kBuffers, size);
        HANDLE ev = frameEvent.get();
        arrived = pool.FrameArrived(winrt::auto_revoke, [ev](auto&&, auto&&) { SetEvent(ev); });
        session = pool.CreateCaptureSession(item);
        ConfigureSession();
        session.StartCapture();
        worker = std::thread([this] { Run(); });
    }

    void Stop() {
        if (worker.joinable()) {
            SetEvent(stopEvent.get());
            worker.join();
        }
        arrived.revoke();
        if (session) { session.Close(); session = nullptr; }
        if (pool) { pool.Close(); pool = nullptr; }
        item = nullptr;
        if (context) { context->ClearState(); context->Flush(); }
        latencyWait.close();
        rtv = nullptr; swap = nullptr; frameTex = nullptr; frameSrv = nullptr;
        context = nullptr; device = nullptr; winrtDevice = nullptr;
    }

private:
    static constexpr int kBuffers = 2; // newest frame is used, older ones are discarded
    static constexpr UINT kPlane = 64 * 36;

    struct Params { UINT inGroups, outGroups, weightOffset, biasOffset, lastLayer; float ratio, pad[2]; };
    struct Tex { com_ptr<ID3D11Texture2D> t; com_ptr<ID3D11ShaderResourceView> srv; com_ptr<ID3D11UnorderedAccessView> uav; };
    struct Buf { com_ptr<ID3D11Buffer> b; com_ptr<ID3D11ShaderResourceView> srv; com_ptr<ID3D11UnorderedAccessView> uav; };

    HWND overlayWnd{};
    int mult = 2;
    int dynamicFps = 320;
    com_ptr<ID3D11Device> device;
    com_ptr<ID3D11DeviceContext> context;
    wdx::Direct3D11::IDirect3DDevice winrtDevice{nullptr};
    com_ptr<IDXGISwapChain2> swap;
    com_ptr<ID3D11RenderTargetView> rtv;
    UINT swapFlags = 0, presentFlags = 0;
    winrt::handle latencyWait, frameEvent, stopEvent, timer;

    wgc::GraphicsCaptureItem item{nullptr};
    wgc::Direct3D11CaptureFramePool pool{nullptr};
    wgc::GraphicsCaptureSession session{nullptr};
    wgc::Direct3D11CaptureFramePool::FrameArrived_revoker arrived;
    winrt::Windows::Graphics::SizeInt32 size{};
    std::thread worker;

    com_ptr<ID3D11ComputeShader> csDown, csPack, csConv, csFlow, csMotion;
    com_ptr<ID3D11VertexShader> vs;
    com_ptr<ID3D11PixelShader> ps;
    com_ptr<ID3D11SamplerState> sampler;
    com_ptr<ID3D11Buffer> cbuffer;
    Buf weights, featA, featB;
    Tex lowRes[2], flow, motionCosts;
    com_ptr<ID3D11Texture2D> frameTex;
    com_ptr<ID3D11ShaderResourceView> frameSrv;

    void CreateDevice() {
        check_hresult(D3D11CreateDevice(nullptr, D3D_DRIVER_TYPE_HARDWARE, nullptr,
            D3D11_CREATE_DEVICE_BGRA_SUPPORT, nullptr, 0, D3D11_SDK_VERSION,
            device.put(), nullptr, context.put()));
        context.as<ID3D11Multithread>()->SetMultithreadProtected(TRUE);
        auto dxgi = device.as<IDXGIDevice>();
        dxgi->SetGPUThreadPriority(7); // may be refused without admin rights
        winrt::com_ptr<::IInspectable> insp;
        check_hresult(CreateDirect3D11DeviceFromDXGIDevice(dxgi.get(), insp.put()));
        winrtDevice = insp.as<wdx::Direct3D11::IDirect3DDevice>();
    }

    com_ptr<ID3DBlob> Compile(const char* entry, const char* target) {
        wchar_t path[MAX_PATH];
        GetModuleFileNameW(nullptr, path, MAX_PATH);
        std::wstring file(path);
        file = file.substr(0, file.find_last_of(L"\\/") + 1) + L"shaders.hlsl";
        com_ptr<ID3DBlob> code, log;
        HRESULT hr = D3DCompileFromFile(file.c_str(), nullptr, nullptr, entry, target,
            D3DCOMPILE_OPTIMIZATION_LEVEL3, 0, code.put(), log.put());
        if (FAILED(hr)) {
            std::wstring msg = L"shaders.hlsl failed to compile";
            if (log) {
                std::string s((char*)log->GetBufferPointer(), log->GetBufferSize());
                msg += L": " + std::wstring(s.begin(), s.end());
            }
            throw winrt::hresult_error(hr, msg);
        }
        return code;
    }

    Tex MakeTex(DXGI_FORMAT fmt, UINT w, UINT h) {
        Tex r;
        D3D11_TEXTURE2D_DESC d{w, h, 1, 1, fmt, {1, 0}, D3D11_USAGE_DEFAULT,
            D3D11_BIND_SHADER_RESOURCE | D3D11_BIND_UNORDERED_ACCESS, 0, 0};
        check_hresult(device->CreateTexture2D(&d, nullptr, r.t.put()));
        check_hresult(device->CreateShaderResourceView(r.t.get(), nullptr, r.srv.put()));
        check_hresult(device->CreateUnorderedAccessView(r.t.get(), nullptr, r.uav.put()));
        return r;
    }

    Buf MakeBuf(UINT count, const void* init) {
        Buf r;
        D3D11_BUFFER_DESC d{count * 16, D3D11_USAGE_DEFAULT,
            D3D11_BIND_SHADER_RESOURCE | D3D11_BIND_UNORDERED_ACCESS, 0,
            D3D11_RESOURCE_MISC_BUFFER_STRUCTURED, 16};
        D3D11_SUBRESOURCE_DATA s{init, 0, 0};
        check_hresult(device->CreateBuffer(&d, init ? &s : nullptr, r.b.put()));
        check_hresult(device->CreateShaderResourceView(r.b.get(), nullptr, r.srv.put()));
        check_hresult(device->CreateUnorderedAccessView(r.b.get(), nullptr, r.uav.put()));
        return r;
    }

    void CreatePipeline() {
        auto cs = [&](const char* name, com_ptr<ID3D11ComputeShader>& out) {
            auto b = Compile(name, "cs_5_0");
            out = nullptr;
            check_hresult(device->CreateComputeShader(b->GetBufferPointer(), b->GetBufferSize(), nullptr, out.put()));
        };
        cs("CSDown", csDown); cs("CSPack", csPack); cs("CSConv", csConv); cs("CSFlow", csFlow); cs("CSMotion", csMotion);
        auto v = Compile("VSMain", "vs_5_0");
        auto p = Compile("PSMain", "ps_5_0");
        vs = nullptr; ps = nullptr; sampler = nullptr; cbuffer = nullptr;
        check_hresult(device->CreateVertexShader(v->GetBufferPointer(), v->GetBufferSize(), nullptr, vs.put()));
        check_hresult(device->CreatePixelShader(p->GetBufferPointer(), p->GetBufferSize(), nullptr, ps.put()));

        D3D11_SAMPLER_DESC sd{};
        sd.Filter = D3D11_FILTER_MIN_MAG_MIP_LINEAR;
        sd.AddressU = sd.AddressV = sd.AddressW = D3D11_TEXTURE_ADDRESS_CLAMP;
        sd.MaxLOD = D3D11_FLOAT32_MAX;
        check_hresult(device->CreateSamplerState(&sd, sampler.put()));
        D3D11_BUFFER_DESC cd{sizeof(Params), D3D11_USAGE_DEFAULT, D3D11_BIND_CONSTANT_BUFFER, 0, 0, 0};
        check_hresult(device->CreateBuffer(&cd, nullptr, cbuffer.put()));

        weights = MakeBuf(sizeof(kWeights) / 16, kWeights);
        featA = MakeBuf(4 * kPlane, nullptr);
        featB = MakeBuf(4 * kPlane, nullptr);
        for (auto& t : lowRes) t = MakeTex(DXGI_FORMAT_R32G32B32A32_FLOAT, 64, 36);
        motionCosts = MakeTex(DXGI_FORMAT_R32G32B32A32_FLOAT, 13, 13);
        flow = MakeTex(DXGI_FORMAT_R16G16B16A16_FLOAT, 64, 36);
    }

    void CreateSwapChain() {
        com_ptr<IDXGIAdapter> adapter;
        check_hresult(device.as<IDXGIDevice>()->GetAdapter(adapter.put()));
        com_ptr<IDXGIFactory5> factory;
        check_hresult(adapter->GetParent(IID_PPV_ARGS(factory.put())));
        BOOL tearing = FALSE;
        factory->CheckFeatureSupport(DXGI_FEATURE_PRESENT_ALLOW_TEARING, &tearing, sizeof(tearing));
        swapFlags = DXGI_SWAP_CHAIN_FLAG_FRAME_LATENCY_WAITABLE_OBJECT | (tearing ? DXGI_SWAP_CHAIN_FLAG_ALLOW_TEARING : 0);
        presentFlags = tearing ? DXGI_PRESENT_ALLOW_TEARING : 0;

        DXGI_SWAP_CHAIN_DESC1 d{};
        d.Width = size.Width; d.Height = size.Height;
        d.Format = DXGI_FORMAT_B8G8R8A8_UNORM;
        d.SampleDesc.Count = 1;
        d.BufferUsage = DXGI_USAGE_RENDER_TARGET_OUTPUT;
        d.BufferCount = 2;
        d.SwapEffect = DXGI_SWAP_EFFECT_FLIP_DISCARD;
        d.Scaling = DXGI_SCALING_STRETCH;
        d.Flags = swapFlags;
        com_ptr<IDXGISwapChain1> sc;
        check_hresult(factory->CreateSwapChainForHwnd(device.get(), overlayWnd, &d, nullptr, nullptr, sc.put()));
        factory->MakeWindowAssociation(overlayWnd, DXGI_MWA_NO_ALT_ENTER);
        swap = sc.as<IDXGISwapChain2>();
        check_hresult(swap->SetMaximumFrameLatency(1)); // DXGI minimum
        latencyWait.attach(swap->GetFrameLatencyWaitableObject());
        CreateTarget();
    }

    void CreateTarget() {
        com_ptr<ID3D11Texture2D> back;
        check_hresult(swap->GetBuffer(0, IID_PPV_ARGS(back.put())));
        rtv = nullptr;
        check_hresult(device->CreateRenderTargetView(back.get(), nullptr, rtv.put()));
    }

    void CreateFrameTexture() {
        D3D11_TEXTURE2D_DESC d{(UINT)size.Width, (UINT)size.Height, 1, 1, DXGI_FORMAT_B8G8R8A8_UNORM,
            {1, 0}, D3D11_USAGE_DEFAULT, D3D11_BIND_SHADER_RESOURCE, 0, 0};
        frameTex = nullptr; frameSrv = nullptr;
        check_hresult(device->CreateTexture2D(&d, nullptr, frameTex.put()));
        check_hresult(device->CreateShaderResourceView(frameTex.get(), nullptr, frameSrv.put()));
    }

    void ConfigureSession() {
        using winrt::Windows::Foundation::Metadata::ApiInformation;
        const wchar_t* type = L"Windows.Graphics.Capture.GraphicsCaptureSession";
        if (ApiInformation::IsPropertyPresent(type, L"IsCursorCaptureEnabled"))
            session.IsCursorCaptureEnabled(false);
        if (ApiInformation::IsPropertyPresent(type, L"IsBorderRequired")) {
            try { session.IsBorderRequired(false); } catch (winrt::hresult_error const&) {}
        }
        // Windows 11 24H2: without this, capture can be limited to about 60 FPS.
        if (ApiInformation::IsPropertyPresent(type, L"MinUpdateInterval"))
            session.MinUpdateInterval(std::chrono::milliseconds(1));
    }

    // ---- worker thread ----------------------------------------------------

    static long long Now() {
        LARGE_INTEGER c, f;
        QueryPerformanceCounter(&c);
        QueryPerformanceFrequency(&f);
        return c.QuadPart / f.QuadPart * 10000000 + c.QuadPart % f.QuadPart * 10000000 / f.QuadPart;
    }

    bool Stopped() const { return WaitForSingleObject(stopEvent.get(), 0) == WAIT_OBJECT_0; }
    bool FrameWaiting() const { return WaitForSingleObject(frameEvent.get(), 0) == WAIT_OBJECT_0; }

    // Returns false if a new real frame arrived (or stop) before the deadline.
    bool WaitUntil(long long deadline) {
        long long sleep = deadline - Now() - 5000; // spin the last 0.5 ms
        if (sleep > 0) {
            LARGE_INTEGER due;
            due.QuadPart = -sleep;
            SetWaitableTimer(timer.get(), &due, 0, nullptr, nullptr, FALSE);
            HANDLE h[3] = {stopEvent.get(), frameEvent.get(), timer.get()};
            if (WaitForMultipleObjects(3, h, FALSE, 1000) != WAIT_OBJECT_0 + 2) return false;
        }
        while (Now() < deadline) {
            if (FrameWaiting() || Stopped()) return false;
            YieldProcessor();
        }
        return !FrameWaiting();
    }

    void Dispatch(ID3D11ComputeShader* shader, UINT srvSlot, std::initializer_list<ID3D11ShaderResourceView*> srvs,
                  UINT uavSlot, ID3D11UnorderedAccessView* uav, UINT groupsZ = 1) {
        context->CSSetShader(shader, nullptr, 0);
        context->CSSetShaderResources(srvSlot, (UINT)srvs.size(), srvs.begin());
        context->CSSetUnorderedAccessViews(uavSlot, 1, &uav, nullptr);
        context->Dispatch(8, 5, groupsZ);
        ID3D11ShaderResourceView* noSrv[7]{};
        ID3D11UnorderedAccessView* noUav = nullptr;
        context->CSSetShaderResources(0, 7, noSrv);
        context->CSSetUnorderedAccessViews(uavSlot, 1, &noUav, nullptr);
    }

    void SetParams(const Params& p) { context->UpdateSubresource(cbuffer.get(), 0, nullptr, &p, 0, 0); }

    void Downscale(int slot) {
        ID3D11SamplerState* s = sampler.get();
        context->CSSetSamplers(0, 1, &s);
        Dispatch(csDown.get(), 0, {frameSrv.get()}, 0, lowRes[slot].uav.get());
    }

    void Infer(int prev, int cur, float ratio) {
        ID3D11Buffer* cb = cbuffer.get();
        context->CSSetConstantBuffers(0, 1, &cb);
        Params p{};
        p.ratio = ratio;
        SetParams(p);
        Dispatch(csPack.get(), 1, {lowRes[prev].srv.get(), lowRes[cur].srv.get()}, 1, featA.uav.get());
        Buf* in = &featA;
        Buf* out = &featB;
        for (int i = 0; i < 4; i++) {
            const LayerInfo& l = kLayers[i];
            p = {l.inGroups, l.outGroups, l.weightOffset, l.biasOffset, i == 3 ? 1u : 0u, ratio, {}};
            SetParams(p);
            Dispatch(csConv.get(), 3, {weights.srv.get(), in->srv.get()}, 1, out->uav.get(), l.outGroups);
            std::swap(in, out);
        }
        Dispatch(csMotion.get(), 1, {lowRes[prev].srv.get(), lowRes[cur].srv.get()}, 0, motionCosts.uav.get());
        Dispatch(csFlow.get(), 4, {in->srv.get(), nullptr, motionCosts.srv.get()}, 2, flow.uav.get());
    }

    void Draw(float ratio) {
        Params p{};
        p.ratio = ratio;
        SetParams(p);
        ID3D11Buffer* cb = cbuffer.get();
        ID3D11SamplerState* s = sampler.get();
        ID3D11RenderTargetView* target = rtv.get();
        ID3D11ShaderResourceView* frame = frameSrv.get();
        ID3D11ShaderResourceView* f = flow.srv.get();
        D3D11_VIEWPORT vp{0, 0, (float)size.Width, (float)size.Height, 0, 1};
        context->IASetPrimitiveTopology(D3D11_PRIMITIVE_TOPOLOGY_TRIANGLELIST);
        context->VSSetShader(vs.get(), nullptr, 0);
        context->PSSetShader(ps.get(), nullptr, 0);
        context->PSSetConstantBuffers(0, 1, &cb);
        context->PSSetSamplers(0, 1, &s);
        context->PSSetShaderResources(0, 1, &frame);
        context->PSSetShaderResources(5, 1, &f);
        context->RSSetViewports(1, &vp);
        context->OMSetRenderTargets(1, &target, nullptr);
        context->Draw(3, 0);
        ID3D11ShaderResourceView* none = nullptr;
        context->PSSetShaderResources(0, 1, &none);
        context->PSSetShaderResources(5, 1, &none);
        context->OMSetRenderTargets(0, nullptr, nullptr);
        HRESULT hr = swap->Present(0, presentFlags);
        check_hresult(hr);
        ++presented;
    }

    // Takes the newest captured frame and throws away anything older.
    bool TakeNewest(long long& timestamp) {
        ResetEvent(frameEvent.get()); // before draining, so no arrival is lost
        wgc::Direct3D11CaptureFrame frame{nullptr};
        for (;;) {
            auto next = pool.TryGetNextFrame();
            if (!next) break;
            if (frame) frame.Close();
            frame = next;
            ++captured;
        }
        if (!frame) return false;
        auto content = frame.ContentSize();
        if (content.Width != size.Width || content.Height != size.Height) {
            frame.Close();
            if (content.Width > 0 && content.Height > 0) Resize(content);
            return false;
        }
        timestamp = frame.SystemRelativeTime().count();
        auto access = frame.Surface().as<::Windows::Graphics::DirectX::Direct3D11::IDirect3DDxgiInterfaceAccess>();
        com_ptr<ID3D11Texture2D> tex;
        check_hresult(access->GetInterface(IID_PPV_ARGS(tex.put())));
        D3D11_BOX box{0, 0, 0, (UINT)size.Width, (UINT)size.Height, 1};
        context->CopySubresourceRegion(frameTex.get(), 0, 0, 0, 0, tex.get(), 0, &box);
        frame.Close();
        return true;
    }

    void Resize(winrt::Windows::Graphics::SizeInt32 s) {
        size = s;
        pool.Recreate(winrtDevice, wdx::DirectXPixelFormat::B8G8R8A8UIntNormalized, kBuffers, size);
        context->ClearState();
        rtv = nullptr;
        check_hresult(swap->ResizeBuffers(0, size.Width, size.Height, DXGI_FORMAT_UNKNOWN, swapFlags));
        CreateTarget();
        CreateFrameTexture();
        resized = true;
    }

    bool resized = false;

    void Run() {
        try {
            winrt::init_apartment(winrt::apartment_type::multi_threaded);
            SetThreadPriority(GetCurrentThread(), THREAD_PRIORITY_TIME_CRITICAL);
            int cur = 0;
            bool havePrev = false, permit = false;
            long long lastStamp = 0;
            double interval = 0;
            // One permit per Present: never start a frame while another is queued.
            auto waitSwap = [&] {
                if (!permit) permit = WaitForSingleObjectEx(latencyWait.get(), 100, TRUE) == WAIT_OBJECT_0;
            };
            HANDLE h[2] = {stopEvent.get(), frameEvent.get()};
            long long next = 0, realTime = 0;
            bool flowReady = false;
            int predictions = 0;
            while (!Stopped()) {
                if (!overlayVisible) {
                    havePrev = flowReady = false;
                    WaitForMultipleObjects(2, h, FALSE, 20);
                    long long ignored = 0;
                    if (FrameWaiting()) TakeNewest(ignored);
                    continue;
                }
                if (FrameWaiting()) {
                    long long stamp = 0;
                    if (!TakeNewest(stamp)) {
                        if (resized) { havePrev = flowReady = false; resized = false; }
                        continue;
                    }
                    long long delta = stamp - lastStamp;
                    lastStamp = stamp;
                    bool usable = havePrev && delta > 0 && delta < 1000000;
                    interval = usable ? (interval > 0 ? interval * 0.8 + delta * 0.2 : double(delta)) : 0;
                    int prev = cur; cur ^= 1;
                    if (mult != 1) Downscale(cur);
                    havePrev = true;
                    flowReady = usable && mult != 1;
                    realTime = Now();
                    predictions = 0;
                    if (flowReady) Infer(prev, cur, 1.0f);
                    if (!next || mult != 0) next = realTime;
                }
                if (!havePrev) {
                    WaitForMultipleObjects(2, h, FALSE, 20);
                    continue;
                }
                double step = mult == 0 ? 10000000.0 / dynamicFps :
                    (interval > 0 ? interval / mult : 166666.0);
                if (mult != 0 && predictions >= mult) {
                    WaitForMultipleObjects(2, h, FALSE, 20);
                    continue;
                }
                if (!WaitUntil(next)) continue;
                waitSwap();
                if (!permit || Stopped() || !overlayVisible || FrameWaiting()) continue;
                float ratio = flowReady && predictions > 0 ?
                    float(std::clamp((Now() - realTime) / interval, 0.0, 1.0)) : 0.0f;
                Draw(ratio);
                permit = false;
                ++predictions;
                next += (long long)step;
                if (next < Now() - (long long)step) next = Now();
            }
        } catch (winrt::hresult_error const& e) {
            error = e.message().c_str();
            failed = true;
        }
    }
};
