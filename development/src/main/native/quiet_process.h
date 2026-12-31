#pragma once
#include <QProcess>
#include <Windows.h>

namespace bridge {
// Only for the private analysis worker and the noninteractive 7z console
// process. MO2 launches and the user's configured programs are unaffected.
inline void noConsole(QProcess& process) {
    process.setCreateProcessArgumentsModifier([](QProcess::CreateProcessArguments* args) {
        args->flags &= ~CREATE_NEW_CONSOLE;
        args->flags |= CREATE_NO_WINDOW;
        args->startupInfo->dwFlags |= STARTF_USESHOWWINDOW;
        args->startupInfo->wShowWindow = SW_HIDE;
    });
}
}
