#pragma once
#include <QtGlobal>
#include <windows.h>

namespace bridge::process {
inline qint64 currentBirth() {
    FILETIME start, exit, kernel, user;
    if (!GetProcessTimes(GetCurrentProcess(), &start, &exit, &kernel, &user)) return 0;
    return (qint64(start.dwHighDateTime) << 32) | start.dwLowDateTime;
}
}
