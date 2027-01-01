#include "host_config.h"
#include <QDir>
#include <QLocale>
#include <windows.h>

namespace bridge {
QString modulePath() {
    HMODULE owner = nullptr;
    static const char anchor = 0;
    if (!GetModuleHandleExW(GET_MODULE_HANDLE_EX_FLAG_FROM_ADDRESS | GET_MODULE_HANDLE_EX_FLAG_UNCHANGED_REFCOUNT,
                            reinterpret_cast<LPCWSTR>(&anchor), &owner)) throw std::runtime_error("Cannot identify Bridge module");
    wchar_t path[32768];
    const auto count = GetModuleFileNameW(owner, path, DWORD(std::size(path)));
    if (!count || count >= std::size(path)) throw std::runtime_error("Cannot locate Bridge module");
    return QDir::fromNativeSeparators(QString::fromWCharArray(path, int(count)));
}
QString dataDirectory() {
    return QFileInfo(modulePath()).absoluteDir().absoluteFilePath("mo2aibridge");
}

Catalog hostCatalog(QString language) {
    if (language.isEmpty() || language == "auto") language = QLocale().name();
    return Catalog(dataDirectory() + "/locale", language);
}
}
