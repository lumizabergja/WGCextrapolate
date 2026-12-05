#pragma once
#include "common.hpp"
#include <dwmapi.h>
#include <string>
#include <vector>
struct WinEntry { HWND hwnd; DWORD pid; std::wstring label; };
inline bool isCloaked(HWND h) {
  BOOL c = FALSE;
  DwmGetWindowAttribute(h, DWMWA_CLOAKED, &c, sizeof c);
  return c != FALSE;
}
inline std::wstring exeName(DWORD pid) {
  std::wstring out = L"?";
  if (HANDLE p = OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, FALSE, pid)) {
    wchar_t buf[MAX_PATH];
    DWORD n = MAX_PATH;
    if (QueryFullProcessImageNameW(p, 0, buf, &n)) {
      std::wstring s(buf, n);
      out = s.substr(s.find_last_of(L"\\/") + 1);
    }
    CloseHandle(p);
  }
  return out;
}
inline std::vector<WinEntry> listWindows() {
  struct Ctx { std::vector<WinEntry> v; } ctx;
  EnumWindows([](HWND h, LPARAM lp) -> BOOL {
    auto* c = reinterpret_cast<Ctx*>(lp);
    if (!IsWindowVisible(h) || GetWindow(h, GW_OWNER) || isCloaked(h)) return TRUE;
    RECT r;
    if (!GetClientRect(h, &r) || r.right < 64 || r.bottom < 64) return TRUE;
    wchar_t title[256];
    GetWindowTextW(h, title, 256);
    if (!title[0]) return TRUE;
    DWORD pid = 0;
    GetWindowThreadProcessId(h, &pid);
    c->v.push_back({h, pid, L"[" + std::to_wstring(pid) + L"] " + exeName(pid) + L" - " + title});
    return TRUE;
  }, reinterpret_cast<LPARAM>(&ctx));
  return ctx.v;
}
inline HWND findWindowForPid(DWORD pid) {
  HWND best = nullptr;
  long bestArea = 0;
  for (auto& e : listWindows()) {
    if (e.pid != pid) continue;
    RECT r;
    GetClientRect(e.hwnd, &r);
    long a = r.right * r.bottom;
    if (a > bestArea) { bestArea = a; best = e.hwnd; }
  }
  return best;
}
inline bool clientRectOnScreen(HWND h, RECT& out) {
  if (!IsWindow(h) || IsIconic(h)) return false;
  RECT c;
  if (!GetClientRect(h, &c)) return false;
  POINT tl{0, 0};
  ClientToScreen(h, &tl);
  out = {tl.x, tl.y, tl.x + c.right, tl.y + c.bottom};
  return true;
}
struct Geo {
  RECT rect{};
  HMONITOR mon = nullptr;
  POINT monOrigin{};
};
inline bool computeGeo(HWND h, Geo& g) {
  RECT r;
  if (!clientRectOnScreen(h, r)) return false;
  g.mon = MonitorFromWindow(h, MONITOR_DEFAULTTONEAREST);
  MONITORINFO mi{sizeof mi};
  if (!GetMonitorInfoW(g.mon, &mi)) return false;
  if (!IntersectRect(&g.rect, &r, &mi.rcMonitor)) return false;
  g.monOrigin = {mi.rcMonitor.left, mi.rcMonitor.top};
  return (g.rect.right - g.rect.left) >= 64 && (g.rect.bottom - g.rect.top) >= 64;
}
