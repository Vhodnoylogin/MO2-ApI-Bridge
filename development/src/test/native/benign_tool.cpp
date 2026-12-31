// The isolated MO2 harness permits only this executable. It has no filesystem
// or network actions, does not start programs and exits even without a client.
#include <windows.h>
#include <cwchar>

namespace {
LRESULT CALLBACK handle(HWND hwnd, UINT message, WPARAM w, LPARAM l) {
    if (message == WM_CLOSE) { PostQuitMessage(23); return 0; }
    if (message == WM_COMMAND && LOWORD(w) == 8) { PostQuitMessage(24); return 0; }
    if (message == WM_TIMER) { PostQuitMessage(25); return 0; }
    return DefWindowProcW(hwnd, message, w, l);
}
}
int WINAPI wWinMain(HINSTANCE instance, HINSTANCE, PWSTR args, int) {
    wchar_t filename[MAX_PATH]{};
    if (!GetModuleFileNameW(nullptr, filename, MAX_PATH)) return 33;
    if (std::wcsstr(filename, L"_loader.exe")) { Sleep(600); return 27; }
    if (std::wcscmp(args, L"--quick") == 0) { Sleep(300); return 26; }
    WNDCLASSW cls{};
    cls.hInstance = instance;
    cls.lpfnWndProc = handle;
    cls.lpszClassName = L"BridgeNativeFixture";
    if (!RegisterClassW(&cls)) return 30;
    const auto hwnd = CreateWindowExW(WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE, cls.lpszClassName,
        L"Bridge owned tool", WS_OVERLAPPED, 0, 0, 140, 52, nullptr, nullptr, instance, nullptr);
    if (!hwnd || !SetTimer(hwnd, 1, 12000, nullptr)) return 31;
    if (!CreateWindowExW(0, L"BUTTON", L"&Confirm", WS_CHILD | BS_PUSHBUTTON,
                         0, 0, 90, 25, hwnd, HMENU(UINT_PTR(8)), instance, nullptr)) return 32;
    MSG msg{};
    while (GetMessageW(&msg, nullptr, 0, 0) > 0) {
        TranslateMessage(&msg);
        DispatchMessageW(&msg);
    }
    return int(msg.wParam);
}
