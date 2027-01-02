#include "launch_registry.h"
#include <QCoreApplication>
#include <QDir>
#include <QFileInfo>
#include <QProcess>
#include <windows.h>
#include <iostream>

using namespace bridge::process;

int main(int argc, char** argv) {
    QCoreApplication app(argc, argv);
    const auto dir = QCoreApplication::applicationDirPath();
    const auto exe = dir + "/bridge-probe.exe";
    if (app.arguments().mid(1) == QStringList{"--fixture-launcher"}) {
        // Allow the caller to retain a handle before the test loader exits.
        Sleep(200);
        return QProcess::startDetached(exe, {"--descendant"}, dir) ? 0 : 1;
    }
    if (app.arguments().mid(1) == QStringList{"--launcher"})
        return QProcess::startDetached(exe, {"--descendant"}, dir) ? 0 : 1;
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
    for (const auto& [image, loader] : {qMakePair(QString("SkyrimVR.exe"), QString("sksevr_loader.exe")),
                                       qMakePair(QString("SkyrimSE.exe"), QString("skse64_loader.exe")),
                                       qMakePair(QString("Skyrim.exe"), QString("skse_loader.exe"))}) {
        const Target target(image, dir);
        if (target.loader != loader) return 25;
        const auto role = [&](const QString& file) {
            Reference pin;
            pin.identity.path = QDir::toNativeSeparators(dir + "/" + file);
            return Launch(target, pin, "probe:p1", file, "probe:r", {}, 1, 5000).root.role;
        };
        if (role(loader.toUpper()) != "loader" || role(image) != "game" ||
            role("skse-tools.exe") != "tool" || role("other/" + loader) != "tool" ||
            role("other/" + image) != "tool") return 26;
        const auto path = QDir::toNativeSeparators(dir + "/" + target.loader);
        if (target.role(path) != "loader" || !target.role(path + ".old").isEmpty() ||
            !target.role(QDir::toNativeSeparators(dir + "/other/" + target.loader)).isEmpty() ||
            target.role(QDir::toNativeSeparators(dir + "/" + image)) != "game") return 7;
    }
    const auto self = GetCurrentProcessId();
    if (Reference::accept(OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION | SYNCHRONIZE, FALSE, self)).handle) return 8;
    const auto own = QDir::toNativeSeparators(QCoreApplication::applicationFilePath());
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
    if (sample.confirmedExit(true) != timing.value("exitTime").toInteger() || sample.watching()) return 17;
    // A loader that exits first cannot authorize sorting its child's files.
    // Exercise this with two test binaries, without an organizer or a game.
    QProcess loader;
    loader.setCreateProcessArgumentsModifier([](QProcess::CreateProcessArguments* args) {
        args->flags |= CREATE_NO_WINDOW;
    });
    loader.start(own, {"--launcher"});
    if (!loader.waitForStarted(3000)) return 18;
    auto parent = Reference::accept(OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION | SYNCHRONIZE, FALSE,
                                               DWORD(loader.processId())));
    target.loader = QFileInfo(own).fileName().toLower();
    target.images.insert(target.loader, own);
    Launch pair(target, parent, "demo:p2", own, "demo:r2", {}, 3, 6000);
    if (!loader.waitForFinished(3000) || loader.exitCode() || parent.alive() != false) return 19;
    pair.refresh();
    const auto family = pair.snapshot();
    if (pair.active() != true || family.value("gameAlive") != true || pair.confirmedExit(true) != 0 || !pair.watching()) return 20;
    if (family.value("process").toObject().value("role") != "loader") return 27;
    if (pair.exitedGame().known() || sample.exitedGame().known()) return 22;
    QDeadlineTimer timeout(5000);
    while (!timeout.hasExpired() && pair.confirmedExit() == 0) Sleep(20);
    const auto end = pair.confirmedExit(true);
    const auto game = pair.snapshot().value("gameChildren").toArray().first().toObject();
    const auto observed = pair.exitedGame();
    if (!observed.known() || observed.born != game.value("creationTime").toInteger() || observed.exited != end)
        return 23;
    if (pair.active() != false || game.value("creationTimeText") != QString::number(observed.born) ||
        family.value("process").toObject().value("creationTimeText") != QString::number(parent.identity.born)) return 24;
    if (end <= parent.observe().exited || game.value("exitTime").toInteger() != end ||
        game.value("evidence") != "parentChain" || game.value("exit") != 28 || pair.watching()) return 21;
    std::cout << "Process roles by image and path, birth, retained child, loader-first exit and sort boundary OK\n";
}
