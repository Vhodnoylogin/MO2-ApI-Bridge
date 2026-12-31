#include "launch_registry.h"
#include <QCoreApplication>
#include <QDir>
#include <QProcess>
#include <windows.h>
#include <iostream>

using namespace bridge::process;

int main(int argc, char** argv) {
    QCoreApplication app(argc, argv);
    const Table rows{{20, {10, "middle.exe"}}, {30, {20, "test.exe"}}, {35, {30, "test.exe"}},
                     {80, {90, "test.exe"}}, {90, {80, "middle.exe"}}, {99, {50, "test.exe"}}};
    Identities roots{{10, {10, 100, 110, "x.exe"}}};
    Identities kids{{20, {20, 105, 0, "middle.exe"}}, {30, {30, 112, 0, "test.exe"}},
                    {35, {35, 114, 0, "test.exe"}}};
    if (candidates(rows, roots, {{"test.exe", {}}}) != QSet<quint32>{20, 30, 35}) return 2;
    if (verify(rows, roots, kids) != QList<quint32>{20, 30, 35}) return 3;
    for (auto parent : QList<Identity>{{10, 106, 110, "x.exe"}, {10, 90, 104, "x.exe"}, {10, 100, 0, ""}}) {
        roots[10] = parent;
        if (!verify(rows, roots, kids).isEmpty()) return 4;
    }
    roots[10] = {10, 100, 110, "x.exe"};
    kids[20].path = "wrong.exe";
    if (!verify(rows, roots, kids).isEmpty()) return 5;
    kids.remove(20);
    if (!verify(rows, roots, kids).isEmpty()) return 6;
    const auto dir = QCoreApplication::applicationDirPath();
    for (const auto& image : {"SkyrimVR.exe", "SkyrimSE.exe", "Skyrim.exe"}) {
        const Target target(image, dir);
        const auto path = QDir::toNativeSeparators(dir + "/" + target.loader);
        if (target.role(path) != "loader" || !target.role(path + ".old").isEmpty() ||
            !target.role(QDir::toNativeSeparators(dir + "/other/" + target.loader)).isEmpty() ||
            target.role(QDir::toNativeSeparators(dir + "/" + image)) != "game") return 7;
    }
    const auto self = GetCurrentProcessId();
    if (Reference::accept(OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION | SYNCHRONIZE, FALSE, self)).handle) return 8;
    const auto own = QDir::toNativeSeparators(QCoreApplication::applicationFilePath());
    const auto exe = dir + "/bridge-probe.exe";
    QProcess tool;
    tool.start(exe, QStringList{});
    if (!tool.waitForStarted(3000)) return 9;
    const auto pid = quint32(tool.processId());
    auto pin = Reference::accept(OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION | SYNCHRONIZE, FALSE, pid));
    if (!pin.liveIdentity() || pin.identity.path.compare(QDir::toNativeSeparators(exe), Qt::CaseInsensitive)) return 10;
    Target target("bridge-probe.exe", dir);
    target.images.insert("bridge-probe.exe", QDir::toNativeSeparators(exe));
    auto sample = Launch(target, pin, "demo:p1", "tool", "demo:r", {}, 1, 5000);
    const auto alive = sample.snapshot();
    if (alive.value("gameAlive") != true || alive.value("gameExitStatus") != "running" ||
        alive.value("process").toObject().value("evidence") != "startApplicationHandle") return 11;
    Reference current;
    current.handle = std::shared_ptr<void>(GetCurrentProcess(), [](void*) {});
    current.identity.pid = self;
    current.identity = current.observe();
    if (!current.identity.known() || current.identity.path.compare(own, Qt::CaseInsensitive)) return 12;
    const auto list = discover({current}, target.images, 1);
    if (list.size() != 1 || list.first().parent != self || !list.first().identity.same(pin.identity) ||
        list.first().card(true).toObject().value("evidence") != "parentChain") return 13;
    if (!discover({current}, {{"bridge-probe.exe", own}}, 1).isEmpty()) return 14;
    WaitForInputIdle(pin.handle.get(), 3000);
    EnumWindows([](HWND w, LPARAM data) -> BOOL {
        DWORD found = 0;
        GetWindowThreadProcessId(w, &found);
        if (found == DWORD(data)) PostMessageW(w, WM_CLOSE, 0, 0);
        return TRUE;
    }, pid);
    if (!tool.waitForFinished(14000) || pin.liveIdentity() || pin.alive() != false) return 15;
    const auto closed = sample.snapshot();
    const auto timing = closed.value("process").toObject();
    if (timing.value("exitTime").toInteger() < timing.value("creationTime").toInteger() ||
        closed.value("gameExit") != 23 || closed.value("gameExitStatus") != "observed") return 16;
    std::cout << "Process links, path, birth, retained child and exit OK\n";
}
