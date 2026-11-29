from pathlib import Path
import sys
root = Path(sys.argv[1] if len(sys.argv)>1 else '.')
def edit(name, pairs):
    p = root / name
    s = p.read_text(encoding='utf-8')
    for old,new in pairs:
        if s.count(old) != 1: raise RuntimeError(f'{name}: expected unique match {old[:80]!r}, got {s.count(old)}')
        s = s.replace(old,new,1)
    p.write_text(s, encoding='utf-8')
edit('src/preview.hpp', [('bool fullscreen, bool vsync);','bool fullscreen, bool vsync, bool exclude_capture = false);')])
edit('src/preview.cpp', [
('    bool fullscreen{};','    bool fullscreen{};\n    bool exclude_capture{};'),
('            case WM_ERASEBKGND:', '''            case WM_MOUSEACTIVATE:
                if (self->exclude_capture) return MA_NOACTIVATE;
                break;
            case WM_NCHITTEST:
                if (self->exclude_capture) return HTTRANSPARENT;
                break;
            case WM_ERASEBKGND:'''),
('const DWORD extended = fullscreen ? WS_EX_TOPMOST | WS_EX_TOOLWINDOW : 0;', 'const DWORD extended = (fullscreen ? WS_EX_TOPMOST | WS_EX_TOOLWINDOW : 0) |\n            (exclude_capture ? WS_EX_NOACTIVATE | WS_EX_TRANSPARENT : 0);'),
('bool fullscreen, bool vsync)\n    : impl_', 'bool fullscreen, bool vsync, bool exclude_capture)\n    : impl_'),
('    preview.vsync = vsync;\n    preview.create_window(destination);\n    preview.create_swap_chain();', '''    preview.vsync = vsync;
    preview.exclude_capture = exclude_capture;
    preview.create_window(destination);
    if (exclude_capture) {
        constexpr DWORD exclude = 0x00000011; // WDA_EXCLUDEFROMCAPTURE
        DWORD actual = 0;
        if (!SetWindowDisplayAffinity(preview.window, exclude) ||
            !GetWindowDisplayAffinity(preview.window, &actual) || actual != exclude)
            throw std::runtime_error("Windows could not enable capture exclusion for the presenter.");
    }
    preview.create_swap_chain();''')])
edit('src/main.cpp', [
('#include <algorithm>', '#include <algorithm>\n#include <array>'),
('    HWND window = nullptr;', '    HWND window = nullptr;\n    bool same_display = false;'),
('void play(const Options& config, DesktopCapture* capture, const OutputInfo& destination,', '''// Startup-only readback: check that NvFBC sees live, nonblank game content
// while the excluded presenter displays two distinct full-screen test colors.
// This is a runtime compatibility check, not a guarantee for all driver states.
using CaptureSignature = std::array<unsigned, 256>;
CaptureSignature capture_signature(DesktopCapture& capture, ID3D11Texture2D* texture, RECT region)
{
    D3D11_TEXTURE2D_DESC desc{};
    texture->GetDesc(&desc);
    if (desc.Format != DXGI_FORMAT_B8G8R8A8_UNORM && desc.Format != DXGI_FORMAT_R8G8B8A8_UNORM)
        throw std::runtime_error("Unsupported NvFBC texture format during exclusion test.");
    if (region.left < 0 || region.top < 0 || region.right <= region.left || region.bottom <= region.top ||
        region.right > static_cast<LONG>(desc.Width) || region.bottom > static_cast<LONG>(desc.Height))
        throw std::runtime_error("Capture region is outside the NvFBC texture.");
    desc.Usage = D3D11_USAGE_STAGING;
    desc.BindFlags = 0; desc.MiscFlags = 0; desc.CPUAccessFlags = D3D11_CPU_ACCESS_READ;
    Microsoft::WRL::ComPtr<ID3D11Texture2D> staging;
    if (FAILED(capture.device()->CreateTexture2D(&desc, nullptr, staging.GetAddressOf())))
        throw std::runtime_error("Could not allocate exclusion-test readback.");
    auto* ctx = capture.context();
    ctx->CopyResource(staging.Get(), texture);
    D3D11_MAPPED_SUBRESOURCE mapped{};
    if (FAILED(ctx->Map(staging.Get(), 0, D3D11_MAP_READ, 0, &mapped)))
        throw std::runtime_error("Could not read exclusion-test texture.");
    CaptureSignature result{};
    for (int y = 0; y < 16; ++y) for (int x = 0; x < 16; ++x) {
        const auto px = region.left + (2*x+1)*(region.right-region.left)/32;
        const auto py = region.top + (2*y+1)*(region.bottom-region.top)/32;
        const auto* pixel = static_cast<const unsigned char*>(mapped.pData) +
            static_cast<size_t>(py)*mapped.RowPitch + static_cast<size_t>(px)*4;
        result[y*16+x] = (unsigned(pixel[0]) << 16) | (unsigned(pixel[1]) << 8) | unsigned(pixel[2]);
    }
    ctx->Unmap(staging.Get(), 0);
    return result;
}

bool validate_exclusion(const Options& config, DesktopCapture& capture, Preview& preview, const bool* stop)
{
    constexpr float colors[2][4] = {{1.f,0.f,1.f,1.f},{0.f,1.f,0.f,1.f}};
    std::optional<CaptureSignature> previous;
    bool changed = false;
    for (unsigned phase = 0; phase < 2; ++phase) {
        const auto deadline = Clock::now() + 3s;
        bool presented = false, observed = false;
        Clock::time_point settled{};
        while (Clock::now() < deadline) {
            if (preview.poll().close || (stop && *stop) || GetForegroundWindow() != config.window) return false;
            if (!presented && preview.frame_ready()) {
                capture.context()->ClearRenderTargetView(preview.target(), colors[phase]);
                if (preview.present() == PresentStatus::presented) {
                    presented = true;
                    settled = Clock::now() + 100ms;
                }
            }
            if (presented) {
                if (auto frame = capture.grab()) {
                    if (Clock::now() >= settled) {
                        auto signature = capture_signature(capture, frame->texture(), client_on_display(config.window, config.source_bounds));
                        unsigned marker = 0, dark = 0;
                        for (auto p : signature) {
                            unsigned a = (p >> 16) & 255, g = (p >> 8) & 255, b = p & 255;
                            if ((phase == 0 && a > 220 && g < 35 && b > 220) ||
                                (phase == 1 && a < 35 && g > 220 && b < 35)) ++marker;
                            if (a < 8 && g < 8 && b < 8) ++dark;
                        }
                        if (marker > 32 || dark > 250)
                            throw std::runtime_error("NvFBC capture exclusion failed (presenter feedback or black capture). No fallback.");
                        if (previous && *previous != signature) changed = true;
                        previous = signature;
                        observed = true;
                        if (phase == 0 || changed) break;
                    }
                }
            }
            std::this_thread::sleep_for(1ms);
        }
        if (!observed) throw std::runtime_error("NvFBC did not return a live frame behind the excluded presenter. No fallback.");
    }
    if (!changed) throw std::runtime_error("Could not verify live game motion behind the presenter. Keep the game moving and press F10 again.");
    return true;
}

void play(const Options& config, DesktopCapture* capture, const OutputInfo& destination,'''),
('    Preview preview(device, destination.monitor, capture != nullptr, config.vsync);','''    Preview preview(device, destination.monitor, capture != nullptr, config.vsync, config.same_display);
    if (config.same_display && !validate_exclusion(config, *capture, preview, stop)) return;'''),
('        if (events.close || (stop && *stop))\n            break;', '''        if (events.close || (stop && *stop) ||
            (config.same_display && GetForegroundWindow() != config.window))
            break;'''),
('if (capture && !renderer.ready() && now - last_frame > 5s)', 'if (capture && (!renderer.ready() || config.same_display) && now - last_frame > 5s)'),
('    bool running_ = false, request_start_ = false, stop_ = false, closing_ = false;', '''    bool running_ = false, request_start_ = false, stop_ = false, closing_ = false;
    HWND requested_window_{};
    static constexpr int Hotkey = 701;'''),
('                case Start: if (!self->running_) self->request_start_ = true; return 0;', '''                case Start:
                    if (!self->running_) {
                        self->requested_window_ = self->selected_window();
                        self->request_start_ = true;
                    }
                    return 0;'''),
('        case WM_CLOSE:\n            self->closing_', '''        case WM_HOTKEY:
            if (wp == Hotkey) {
                if (self->running_) self->stop_ = true;
                else {
                    HWND active = GetForegroundWindow();
                    DWORD pid = 0;
                    if (active) GetWindowThreadProcessId(active, &pid);
                    if (active && pid && pid != GetCurrentProcessId() && IsWindowVisible(active) && !IsIconic(active)) {
                        self->requested_window_ = active;
                        self->request_start_ = true;
                    }
                }
                return 0;
            }
            break;
        case WM_CLOSE:
            self->closing_'''),
('        auto window = selected_window();\n        if (!window || !IsWindow(window))', '        auto window = requested_window_;\n        requested_window_ = nullptr;\n        if (!window || !IsWindow(window))'),
('            const auto& destination = select_destination(outputs, nullptr, &*source);\n            Options config;', '''            // The launcher always targets the game's display. CLI dual-display mode is unchanged.
            ShowWindow(root_, SW_HIDE);
            if (GetForegroundWindow() != window) SetForegroundWindow(window);
            if (GetForegroundWindow() != window)
                throw std::runtime_error("Focus the game and press F10 to start without changing focus.");
            const auto& destination = *source;
            Options config;
            config.same_display = true;'''),
('            SetWindowTextW(status_, L"Capturing selected window. Click Stop to return.");','            SetWindowTextW(status_, L"F10 stops capture. Alt+Tab also stops capture.");'),
('        running_ = false;\n        EnableWindow(combo_', '        running_ = false;\n        if (!closing_) ShowWindow(root_, SW_SHOWNOACTIVATE);\n        EnableWindow(combo_'),
('L"Select a visible window, then Start."', 'L"Focus your game and press F10 to start/stop."'),
('        refresh_windows();\n        ShowWindow(root_, SW_SHOW);','''        refresh_windows();
        if (!RegisterHotKey(root_, Hotkey, MOD_NOREPEAT, VK_F10))
            throw std::runtime_error("F10 is already registered by another application.");
        ShowWindow(root_, SW_SHOW);'''),
('        DestroyWindow(root_);\n        UnregisterClassW', '        UnregisterHotKey(root_, Hotkey);\n        DestroyWindow(root_);\n        UnregisterClassW')])
edit('README.md', [('The preview still requires a separate non-overlapping display.', 'The launcher uses the selected game display. Focus the game and press F10 to start or stop. It hides without activating the presenter, requests Windows capture exclusion, and checks NvFBC for live nonblank frames behind two test colors before running. If exclusion fails or live motion cannot be verified, it stops with an error. Keep the game moving during startup. Alt+Tab stops the session. Legacy NvFBC may not honor Windows capture exclusion, so single-monitor compatibility is experimental. The command-line live preview retains the separate-display requirement.')])
