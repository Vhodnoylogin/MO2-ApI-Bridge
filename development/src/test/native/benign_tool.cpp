// The isolated MO2 harness permits only this executable. It never starts a
// child. Fresh output is opt-in, exclusively inside the private lab.
#include <windows.h>
#include <cwchar>
#include <string>

namespace {
bool outputs(const std::wstring& image) {
    const auto pos = image.rfind(L"\\game-copy\\");
    if (pos == std::wstring::npos || image.find(L"\\target\\host-check\\") == std::wstring::npos) return true;
    const auto lab = image.substr(0, pos);
    for (auto flag : {L"\\test-loader-only", L"\\test-fw-output"})
        if (GetFileAttributesW((lab + flag).c_str()) == INVALID_FILE_ATTRIBUTES) return true;
    const bool mixed = GetFileAttributesW((lab + L"\\test-fw-both").c_str()) != INVALID_FILE_ATTRIBUTES;
    const auto overwrite = lab + (image.ends_with(L"\\sksevr_loader.exe") ? L"\\native-test-vr" : L"\\native-test-se")
                           + L"\\overwrite\\";
    for (auto folder : {L"SKSE\\Plugins\\CommunityShaders", L"ShaderCache", L"SKSE\\Plugins\\FasterFileCopy_cache",
                        L"CellOffsets", L"BridgeWatchdog"}) {
        // Send four files through USVFS and one through the private physical
        // Overwrite to exercise both of the manager's commands together.
        const auto data = mixed && !std::wcscmp(folder, L"BridgeWatchdog") ? overwrite : lab + L"\\game-copy\\Data\\";
        const auto relative = std::wstring(folder) + L"\\тест-" + std::to_wstring(GetCurrentProcessId()) + L".bin";
        for (auto n = relative.find(L'\\'); n != relative.npos; n = relative.find(L'\\', n + 1))
            if (!CreateDirectoryW((data + relative.substr(0, n)).c_str(), nullptr) && GetLastError() != ERROR_ALREADY_EXISTS)
                return false;
        const auto handle = CreateFileW((data + relative).c_str(), GENERIC_WRITE, 0, nullptr, CREATE_NEW,
                                        FILE_ATTRIBUTE_NORMAL, nullptr);
        if (handle == INVALID_HANDLE_VALUE) return false;
        DWORD size = 0;
        const DWORD bytes = DWORD(relative.size() * sizeof(wchar_t));
        const bool ok = WriteFile(handle, relative.data(), bytes, &size, nullptr) && size == bytes;
        CloseHandle(handle);
        if (!ok) return false;
    }
    return true;
}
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
    if (std::wcsstr(filename, L"_loader.exe")) {
        const bool ok = outputs(filename);
        Sleep(1200);
        return ok ? 27 : 34;
    }
    if (std::wcscmp(args, L"--quick") == 0) { Sleep(300); return 26; }
    if (std::wcscmp(args, L"--descendant") == 0) {
        wchar_t mode[2]{};
        const bool extended = GetEnvironmentVariableW(L"BRIDGE_PROBE_LONG", mode, 2) == 1 && mode[0] == L'1';
        Sleep(extended ? 30000 : 1500);
        return 28;
    }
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
