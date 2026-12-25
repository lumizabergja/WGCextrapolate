#include "engine.h"
#include <vector>

namespace {
enum { ID_LIST = 101, ID_REFRESH, ID_START, ID_STOP, ID_MULT };
HWND ui, list, multBox, startBtn, stopBtn, status, overlay, target, fpsBox;
std::vector<HWND> games;
Engine engine;

LRESULT CALLBACK OverlayProc(HWND h, UINT m, WPARAM w, LPARAM l) {
    if (m == WM_NCHITTEST) return HTTRANSPARENT;
    if (m == WM_MOUSEACTIVATE) return MA_NOACTIVATE;
    return DefWindowProcW(h, m, w, l);
}

BOOL CALLBACK AddWindow(HWND h, LPARAM) {
    if (h == ui || h == overlay || !IsWindowVisible(h) || GetWindow(h, GW_OWNER)) return TRUE;
    if (GetWindowLongPtrW(h, GWL_EXSTYLE) & WS_EX_TOOLWINDOW) return TRUE;
    DWORD cloaked = 0;
    DwmGetWindowAttribute(h, DWMWA_CLOAKED, &cloaked, sizeof(cloaked));
    wchar_t title[256];
    if (cloaked || !GetWindowTextW(h, title, 256)) return TRUE;
    DWORD pid = 0;
    GetWindowThreadProcessId(h, &pid);
    std::wstring text = std::wstring(title) + L"  (PID " + std::to_wstring(pid) + L")";
    SendMessageW(list, CB_ADDSTRING, 0, (LPARAM)text.c_str());
    games.push_back(h);
    return TRUE;
}

void Refresh() {
    games.clear();
    SendMessageW(list, CB_RESETCONTENT, 0, 0);
    EnumWindows(AddWindow, 0);
    if (!games.empty()) SendMessageW(list, CB_SETCURSEL, 0, 0);
}

void SetRunning(bool running) {
    EnableWindow(startBtn, !running);
    EnableWindow(stopBtn, running);
    EnableWindow(list, !running);
    EnableWindow(multBox, !running);
    EnableWindow(fpsBox, !running);
}

void Stop(const wchar_t* message) {
    engine.overlayVisible = false;
    engine.Stop();
    if (overlay) { DestroyWindow(overlay); overlay = nullptr; }
    target = nullptr;
    SetRunning(false);
    SetWindowTextW(status, message);
}

// Keeps the overlay on the game, and only while the game is in front.
void Follow() {
    if (!overlay) return;
    RECT r{};
    bool show = GetForegroundWindow() == target && !IsIconic(target) &&
        SUCCEEDED(DwmGetWindowAttribute(target, DWMWA_EXTENDED_FRAME_BOUNDS, &r, sizeof(r)));
    if (show) {
        SetWindowPos(overlay, HWND_TOPMOST, r.left, r.top, r.right - r.left, r.bottom - r.top,
                     SWP_NOACTIVATE | SWP_SHOWWINDOW);
    } else if (IsWindowVisible(overlay)) {
        ShowWindow(overlay, SW_HIDE);
    }
    engine.overlayVisible = show;
}

void Start() {
    int i = (int)SendMessageW(list, CB_GETCURSEL, 0, 0);
    if (i < 0 || i >= (int)games.size() || !IsWindow(games[i])) {
        SetWindowTextW(status, L"Pick a game window first (press Refresh).");
        return;
    }
    target = games[i];
    int mult = (int)SendMessageW(multBox, CB_GETCURSEL, 0, 0) + 1;
    if (mult == 7) mult = 0;
    wchar_t fpsText[16]{};
    GetWindowTextW(fpsBox, fpsText, 16);
    int fps = _wtoi(fpsText);
    if (fps < 30 || fps > 1000) fps = 320;
    overlay = CreateWindowExW(
        WS_EX_TOPMOST | WS_EX_LAYERED | WS_EX_TRANSPARENT | WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW,
        L"NanoOverlay", L"", WS_POPUP, 0, 0, 64, 64, nullptr, nullptr, GetModuleHandleW(nullptr), nullptr);
    SetLayeredWindowAttributes(overlay, 0, 255, LWA_ALPHA);
    SetWindowDisplayAffinity(overlay, WDA_EXCLUDEFROMCAPTURE);
    try {
        engine.Start(target, overlay, mult, fps);
    } catch (winrt::hresult_error const& e) {
        std::wstring msg = e.message().c_str();
        Stop(L"Start failed.");
        MessageBoxW(ui, msg.c_str(), L"NanoExtrap", MB_ICONERROR);
        return;
    }
    SetRunning(true);
    SetWindowTextW(status, L"Running. Switch to the game. F8 stops.");
    if (IsIconic(target)) ShowWindow(target, SW_RESTORE);
    SetForegroundWindow(target);
}

LRESULT CALLBACK UiProc(HWND h, UINT m, WPARAM w, LPARAM l) {
    switch (m) {
    case WM_COMMAND:
        if (LOWORD(w) == ID_REFRESH) Refresh();
        if (LOWORD(w) == ID_START) Start();
        if (LOWORD(w) == ID_STOP) Stop(L"Stopped.");
        return 0;
    case WM_HOTKEY:
        if (overlay) Stop(L"Stopped.");
        return 0;
    case WM_TIMER:
        if (!overlay) return 0;
        if (w == 1) { // position
            if (engine.failed) {
                std::wstring msg = engine.error;
                Stop(L"Stopped because of an error.");
                MessageBoxW(ui, msg.c_str(), L"NanoExtrap", MB_ICONERROR);
            } else if (!IsWindow(target)) {
                Stop(L"The game window closed.");
            } else {
                Follow();
            }
        } else if (engine.overlayVisible) { // once a second
            std::wstring s = L"Capture " + std::to_wstring(engine.captured.exchange(0)) +
                             L" FPS  |  Output " + std::to_wstring(engine.presented.exchange(0)) + L" FPS";
            SetWindowTextW(status, s.c_str());
        }
        return 0;
    case WM_DESTROY:
        Stop(L"");
        PostQuitMessage(0);
        return 0;
    }
    return DefWindowProcW(h, m, w, l);
}
}

int WINAPI wWinMain(HINSTANCE inst, HINSTANCE, PWSTR, int show) {
    SetProcessDpiAwarenessContext(DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2);
    winrt::init_apartment(winrt::apartment_type::single_threaded);
    if (!wgc::GraphicsCaptureSession::IsSupported()) {
        MessageBoxW(nullptr, L"Windows Graphics Capture is not supported on this PC.", L"NanoExtrap", MB_ICONERROR);
        return 1;
    }

    WNDCLASSW wc{};
    wc.hInstance = inst;
    wc.lpfnWndProc = OverlayProc;
    wc.lpszClassName = L"NanoOverlay";
    RegisterClassW(&wc);
    wc.lpfnWndProc = UiProc;
    wc.lpszClassName = L"NanoUi";
    wc.hbrBackground = (HBRUSH)(COLOR_BTNFACE + 1);
    wc.hCursor = LoadCursorW(nullptr, IDC_ARROW);
    RegisterClassW(&wc);

    UINT dpi = GetDpiForSystem();
    auto px = [dpi](int v) { return MulDiv(v, dpi, 96); };
    RECT r{0, 0, px(480), px(160)};
    DWORD style = WS_OVERLAPPED | WS_CAPTION | WS_SYSMENU | WS_MINIMIZEBOX;
    AdjustWindowRectExForDpi(&r, style, FALSE, 0, dpi);
    ui = CreateWindowExW(0, L"NanoUi", L"NanoExtrap (WGC)", style, CW_USEDEFAULT, CW_USEDEFAULT,
                         r.right - r.left, r.bottom - r.top, nullptr, nullptr, inst, nullptr);

    HFONT font = CreateFontW(-px(14), 0, 0, 0, FW_NORMAL, 0, 0, 0, DEFAULT_CHARSET, 0, 0, CLEARTYPE_QUALITY, 0, L"Segoe UI");
    auto make = [&](const wchar_t* cls, const wchar_t* text, DWORD s, int x, int y, int cx, int cy, int id) {
        HWND c = CreateWindowExW(0, cls, text, WS_CHILD | WS_VISIBLE | s, px(x), px(y), px(cx), px(cy),
                                 ui, (HMENU)(INT_PTR)id, inst, nullptr);
        SendMessageW(c, WM_SETFONT, (WPARAM)font, TRUE);
        return c;
    };
    make(L"STATIC", L"Game window", 0, 12, 10, 200, 20, 0);
    list = make(L"COMBOBOX", L"", CBS_DROPDOWNLIST | WS_VSCROLL, 12, 32, 360, 300, ID_LIST);
    make(L"BUTTON", L"Refresh", 0, 380, 31, 88, 28, ID_REFRESH);
    make(L"STATIC", L"Multiplier", 0, 12, 76, 70, 20, 0);
    multBox = make(L"COMBOBOX", L"", CBS_DROPDOWNLIST, 86, 72, 90, 200, ID_MULT);
    for (auto s : {L"1x (off)", L"2x", L"3x", L"4x", L"5x", L"6x", L"Dynamic"}) SendMessageW(multBox, CB_ADDSTRING, 0, (LPARAM)s);
    SendMessageW(multBox, CB_SETCURSEL, 6, 0);
    make(L"STATIC", L"FPS", 0, 184, 76, 32, 20, 0);
    fpsBox = make(L"EDIT", L"320", WS_BORDER | ES_NUMBER, 218, 72, 54, 26, 0);
    startBtn = make(L"BUTTON", L"Start", 0, 280, 71, 90, 30, ID_START);
    stopBtn = make(L"BUTTON", L"Stop", 0, 378, 71, 90, 30, ID_STOP);
    status = make(L"STATIC", L"Stopped.", 0, 12, 122, 456, 22, 0);

    SetRunning(false);
    Refresh();
    RegisterHotKey(ui, 1, MOD_NOREPEAT, VK_F8);
    SetTimer(ui, 1, 100, nullptr);
    SetTimer(ui, 2, 1000, nullptr);
    ShowWindow(ui, show);

    MSG msg;
    while (GetMessageW(&msg, nullptr, 0, 0) > 0) {
        if (IsDialogMessageW(ui, &msg)) continue;
        TranslateMessage(&msg);
        DispatchMessageW(&msg);
    }
    engine.Stop();
    return 0;
}
