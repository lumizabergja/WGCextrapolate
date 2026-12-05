#include "common.hpp"
#include "engine.hpp"
#include "winutil.hpp"
#include <timeapi.h>
#include <cstdio>
#include <string>
#include <vector>

enum : int {
  ID_WIN = 101, ID_REFRESH, ID_PID, ID_OUT, ID_MULT, ID_LEAD, ID_START, ID_STATUS,
  TIMER_UI = 1, HK_TOGGLE = 1
};
static Engine g_engine;
static HWND g_main, g_overlay, hWin, hPid, hOut, hMult, hLead, hStart, hStatus;
static std::vector<WinEntry> g_wins;
static Settings g_last;
static bool g_want = false;
static bool g_affinityOk = false;
static bool g_stopping = false, g_closing = false, g_shown = false;
static double g_startTime = 0;
static std::wstring widen(const std::string& s) {
  if (s.empty()) return L"";
  int n = MultiByteToWideChar(CP_UTF8, 0, s.c_str(), -1, nullptr, 0);
  std::wstring w(n, 0);
  MultiByteToWideChar(CP_UTF8, 0, s.c_str(), -1, w.data(), n);
  if (!w.empty() && w.back() == 0) w.pop_back();
  return w;
}
static void setStatus(const std::wstring& s) { SetWindowTextW(hStatus, s.c_str()); }
static void refreshList() {
  g_wins = listWindows();
  SendMessageW(hWin, CB_RESETCONTENT, 0, 0);
  for (auto& e : g_wins) SendMessageW(hWin, CB_ADDSTRING, 0, (LPARAM)e.label.c_str());
}
static Settings readSettings() {
  wchar_t b[64];
  Settings s;
  GetWindowTextW(hPid, b, 64);  s.pid = (DWORD)wcstoul(b, nullptr, 10);
  GetWindowTextW(hOut, b, 64);  s.outputId = _wtoi(b);
  GetWindowTextW(hLead, b, 64); s.leadMs = (float)_wtof(b);
  s.multiplier = (int)SendMessageW(hMult, CB_GETCURSEL, 0, 0) + 2;
  return s;
}
static void startEngine() {
  if (g_stopping || g_closing) return;
  g_last = readSettings();
  std::string err;
  if (!g_engine.start(g_overlay, g_last, err)) {
    g_want = false;
    g_stopping = !g_engine.finished();
    SetWindowTextW(hStart, L"Start");
    setStatus(L"Could not start: " + widen(err));
    return;
  }
  g_want = true;
  g_shown = false;
  g_startTime = nowMs();
  SetWindowTextW(hStart, L"Stop");
  setStatus(L"Initializing NvFBC, CUDA, NVOFA and Vulkan...");
}
static void stopEngine() {
  g_engine.requestStop();
  g_want = false;
  g_stopping = true;
  g_shown = false;
  SetWindowTextW(hStart, L"Stopping...");
  setStatus(L"Stopping GPU workers...");
}
static void toggle() { if (g_want) stopEngine(); else if (!g_stopping) startEngine(); }
static void onTimer() {
  if (g_stopping || g_closing) {
    if (!g_engine.reap()) return;
    g_stopping = false;
    if (g_closing) { DestroyWindow(g_main); return; }
    SetWindowTextW(hStart, L"Start");
    std::string why = g_engine.error();
    setStatus(why.empty() ? L"Stopped." : L"Stopped: " + widen(why));
    return;
  }
  if (!g_want) return;
  if (!g_engine.running() || g_engine.restartRequested) {
    std::string why = g_engine.error();
    stopEngine();
    if (!why.empty()) setStatus(L"Stopping: " + widen(why));
    return;
  }
  if (!g_engine.ready()) {
    if (nowMs() - g_startTime > 15000.0) {
      stopEngine();
      setStatus(L"GPU initialization timed out; stopping workers.");
    }
    return;
  }
  if (!g_shown) { ShowWindow(g_overlay, SW_SHOWNOACTIVATE); g_shown = true; }
  wchar_t b[512];
  swprintf(b, 512, L"Running   real %.0f fps  ->  out %.0f fps\r\nNVOFA %.2f ms   warp %.2f ms\r\n%ls",
           g_engine.stats.realFps.load(), g_engine.stats.outFps.load(),
           g_engine.stats.ofaMs.load(), g_engine.stats.genMs.load(),
           g_affinityOk ? L"Overlay exclusion requested (NvFBC support unverified)." :
                          L"WARNING: overlay can't be excluded from capture; expect a feedback loop.");
  setStatus(b);
}
static LRESULT CALLBACK OverlayProc(HWND h, UINT m, WPARAM w, LPARAM l) {
  if (m == WM_NCHITTEST) return HTTRANSPARENT;
  if (m == WM_ERASEBKGND) return 1;
  return DefWindowProcW(h, m, w, l);
}
static LRESULT CALLBACK MainProc(HWND h, UINT m, WPARAM w, LPARAM l) {
  switch (m) {
    case WM_CREATE: {
      HINSTANCE hi = GetModuleHandleW(nullptr);
      auto label = [&](const wchar_t* t, int x, int y, int cw) {
        CreateWindowW(L"STATIC", t, WS_CHILD | WS_VISIBLE, x, y + 3, cw, 20, h, nullptr, hi, nullptr);
      };
      label(L"Game window", 12, 10, 98);
      hWin = CreateWindowW(L"COMBOBOX", L"", WS_CHILD | WS_VISIBLE | CBS_DROPDOWNLIST | WS_VSCROLL,
                           112, 10, 330, 300, h, (HMENU)ID_WIN, hi, nullptr);
      CreateWindowW(L"BUTTON", L"Refresh", WS_CHILD | WS_VISIBLE, 452, 9, 96, 24, h, (HMENU)ID_REFRESH, hi, nullptr);
      label(L"PID", 12, 44, 98);
      hPid = CreateWindowW(L"EDIT", L"", WS_CHILD | WS_VISIBLE | WS_BORDER | ES_NUMBER, 112, 44, 100, 22, h, (HMENU)ID_PID, hi, nullptr);
      label(L"NvFBC output", 232, 44, 98);
      hOut = CreateWindowW(L"EDIT", L"0", WS_CHILD | WS_VISIBLE | WS_BORDER | ES_NUMBER, 332, 44, 60, 22, h, (HMENU)ID_OUT, hi, nullptr);
      label(L"Generation", 12, 76, 98);
      hMult = CreateWindowW(L"COMBOBOX", L"", WS_CHILD | WS_VISIBLE | CBS_DROPDOWNLIST, 112, 76, 100, 200, h, (HMENU)ID_MULT, hi, nullptr);
      for (const wchar_t* s : {L"2x", L"3x", L"4x", L"5x", L"6x"}) SendMessageW(hMult, CB_ADDSTRING, 0, (LPARAM)s);
      SendMessageW(hMult, CB_SETCURSEL, 0, 0);
      label(L"Extra lead (ms)", 232, 76, 98);
      hLead = CreateWindowW(L"EDIT", L"0", WS_CHILD | WS_VISIBLE | WS_BORDER, 332, 76, 60, 22, h, (HMENU)ID_LEAD, hi, nullptr);
      hStart = CreateWindowW(L"BUTTON", L"Start", WS_CHILD | WS_VISIBLE, 12, 110, 130, 30, h, (HMENU)ID_START, hi, nullptr);
      CreateWindowW(L"STATIC", L"Ctrl+Alt+F10 toggles from inside the game.", WS_CHILD | WS_VISIBLE, 156, 117, 380, 20, h, nullptr, hi, nullptr);
      hStatus = CreateWindowW(L"STATIC", L"Idle.", WS_CHILD | WS_VISIBLE, 12, 152, 536, 70, h, (HMENU)ID_STATUS, hi, nullptr);
      HFONT f = (HFONT)GetStockObject(DEFAULT_GUI_FONT);
      EnumChildWindows(h, [](HWND c, LPARAM lf) -> BOOL { SendMessageW(c, WM_SETFONT, (WPARAM)lf, TRUE); return TRUE; }, (LPARAM)f);
      refreshList();
      RegisterHotKey(h, HK_TOGGLE, MOD_CONTROL | MOD_ALT | MOD_NOREPEAT, VK_F10);
      SetTimer(h, TIMER_UI, 250, nullptr);
      return 0;
    }
    case WM_COMMAND:
      switch (LOWORD(w)) {
        case ID_REFRESH: refreshList(); break;
        case ID_WIN:
          if (HIWORD(w) == CBN_SELCHANGE) {
            int i = (int)SendMessageW(hWin, CB_GETCURSEL, 0, 0);
            if (i >= 0 && i < (int)g_wins.size()) SetWindowTextW(hPid, std::to_wstring(g_wins[i].pid).c_str());
          }
          break;
        case ID_START: toggle(); break;
      }
      return 0;
    case WM_HOTKEY: if (w == HK_TOGGLE) toggle(); return 0;
    case WM_TIMER: if (w == TIMER_UI) onTimer(); return 0;
    case WM_CLOSE:
      g_closing = true;
      stopEngine();
      return 0;
    case WM_DESTROY:
      KillTimer(h, TIMER_UI);
      UnregisterHotKey(h, HK_TOGGLE);
      g_engine.stop();
      PostQuitMessage(0);
      return 0;
  }
  return DefWindowProcW(h, m, w, l);
}
int WINAPI wWinMain(HINSTANCE hi, HINSTANCE, PWSTR, int show) {
  SetProcessDpiAwarenessContext(DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2);
  timeBeginPeriod(1);
  WNDCLASSW oc{};
  oc.lpfnWndProc = OverlayProc; oc.hInstance = hi; oc.lpszClassName = L"ExtrapOverlay";
  oc.hbrBackground = (HBRUSH)GetStockObject(BLACK_BRUSH);
  RegisterClassW(&oc);
  g_overlay = CreateWindowExW(WS_EX_TOPMOST | WS_EX_LAYERED | WS_EX_TRANSPARENT | WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW,
                              L"ExtrapOverlay", L"extrap overlay", WS_POPUP, 0, 0, 64, 64, nullptr, nullptr, hi, nullptr);
  SetLayeredWindowAttributes(g_overlay, 0, 255, LWA_ALPHA);
  g_affinityOk = SetWindowDisplayAffinity(g_overlay, WDA_EXCLUDEFROMCAPTURE) != 0;
  WNDCLASSW mc{};
  mc.lpfnWndProc = MainProc; mc.hInstance = hi; mc.lpszClassName = L"ExtrapMain";
  mc.hCursor = LoadCursorW(nullptr, IDC_ARROW);
  mc.hbrBackground = (HBRUSH)(COLOR_BTNFACE + 1);
  RegisterClassW(&mc);
  g_main = CreateWindowExW(0, L"ExtrapMain", L"Frame extrapolation (NvFBC + NVOFA)",
                           WS_OVERLAPPED | WS_CAPTION | WS_SYSMENU | WS_MINIMIZEBOX,
                           CW_USEDEFAULT, CW_USEDEFAULT, 576, 270, nullptr, nullptr, hi, nullptr);
  ShowWindow(g_main, show);
  MSG msg;
  while (GetMessageW(&msg, nullptr, 0, 0) > 0) { TranslateMessage(&msg); DispatchMessageW(&msg); }
  timeEndPeriod(1);
  return 0;
}
