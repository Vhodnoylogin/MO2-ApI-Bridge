#include "host_signals.h"
#include <imoinfo.h>
#include <imodlist.h>
#include <ipluginlist.h>
#include <iplugingame.h>
#include <QCoreApplication>
#include <QDir>
#include <QMainWindow>
#include <QSet>
#include <windows.h>
#include <tlhelp32.h>

namespace bridge {
namespace {
QString local(QString path) { return QDir::toNativeSeparators(QDir::cleanPath(path)); }

template<typename T> QStringList keys(const T& states) {
    QStringList result;
    for (const auto& item : states) result.append(item.first);
    return result;
}

bool scan(const QSet<QString>& names, QMap<quint32, QString>& matches) {
    const auto snap = CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0);
    if (snap == INVALID_HANDLE_VALUE) return false;
    PROCESSENTRY32W entry{};
    entry.dwSize = sizeof entry;
    for (BOOL valid = Process32FirstW(snap, &entry); valid; valid = Process32NextW(snap, &entry)) {
        const auto filename = QString::fromWCharArray(entry.szExeFile);
        if (names.contains(filename.toLower())) matches.insert(entry.th32ProcessID, filename);
    }
    const bool complete = GetLastError() == ERROR_NO_MORE_FILES;
    CloseHandle(snap);
    return complete;
}
}

HostSignals::HostSignals(MOBase::IOrganizer& host, QObject* parent) : QObject(parent) {
    QPointer<HostSignals> self(this);
    auto add = [self](const QString& type, const QStringList& names = {}) {
        if (self) self->events.add(type, names);
    };
    auto bind = [&](const char* name, auto subscribe) {
        try { events.hook(name, subscribe()); }
        catch (...) { events.hook(name, false); }
    };
    auto* mods = host.modList();
    auto* plugins = host.pluginList();
    bind("onModStateChanged", [&] { return mods && mods->onModStateChanged(
        [add](const auto& states) { add("mods.state", keys(states)); }); });
    bind("onModMoved", [&] { return mods && mods->onModMoved(
        [add](const QString& name, int, int) { add("mods.moved", {name}); }); });
    bind("onModInstalled", [&] { return mods && mods->onModInstalled(
        [add](MOBase::IModInterface*) { add("mods.installed"); }); });
    bind("onModRemoved", [&] { return mods && mods->onModRemoved(
        [add](const QString& name) { add("mods.removed", {name}); }); });
    bind("onPluginStateChanged", [&] { return plugins && plugins->onPluginStateChanged(
        [add](const auto& states) { add("plugins.state", keys(states)); }); });
    bind("onPluginMoved", [&] { return plugins && plugins->onPluginMoved(
        [add](const QString& name, int, int) { add("plugins.moved", {name}); }); });
    bind("onRefreshed", [&] { return plugins && plugins->onRefreshed([add] { add("plugins.refreshed"); }); });
    bind("onProfileChanged", [&] { return host.onProfileChanged(
        [add](MOBase::IProfile*, MOBase::IProfile*) { add("profiles.changed"); }); });
    bind("onProfileCreated", [&] { return host.onProfileCreated(
        [add](MOBase::IProfile*) { add("profiles.created"); }); });
    bind("onProfileRemoved", [&] { return host.onProfileRemoved(
        [add](const QString& name) { add("profiles.removed", {name}); }); });
    bind("onProfileRenamed", [&] { return host.onProfileRenamed(
        [add](MOBase::IProfile*, const QString& old, const QString& name) { add("profiles.renamed", {old, name}); }); });
    const bool begins = host.onAboutToRun([self](const QString& path) {
        if (self) {
            QMutexLocker guard(&self->lock);
            ++self->launched[path];
        }
        return true;
    });
    const bool ends = host.onFinishedRun([self](const QString& path, unsigned int) {
        if (self) {
            QMutexLocker guard(&self->lock);
            if (--self->launched[path] <= 0) self->launched.remove(path);
        }
    });
    observedRuns = begins && ends;
}

QStringList HostSignals::pendingLaunches() {
    QMutexLocker guard(&lock);
    return launched.keys();
}

void HostSignals::resetLaunches() {
    QMutexLocker guard(&lock);
    launched.clear();
}

QJsonValue HostSignals::busy(const QString& game, QMainWindow* window) {
    QMutexLocker guard(&lock);
    const auto paths = launched.keys();
    guard.unlock();
    QSet<QString> names{game.toLower()};
    for (const auto& name : paths) names.insert(QFileInfo(name).fileName().toLower());
    QMap<quint32, QString> found;
    const bool complete = scan(names, found) && observedRuns;
    const bool locked = !window || !window->isEnabled() || !IsWindowEnabled(HWND(window->winId()));
    if (complete && !locked && paths.isEmpty() && found.isEmpty()) return QJsonValue::Null;
    auto apps = found.values();
    apps.sort();
    QJsonArray ids;
    for (const auto pid : found.keys()) ids.append(qint64(pid));
    return QJsonObject{{"app", apps.isEmpty() ? QJsonValue(QJsonValue::Null) : QJsonValue(apps.first())},
        {"pids", ids}, {"isGame", !apps.isEmpty() && apps.first().compare(game, Qt::CaseInsensitive) == 0},
        {"viaMO2", !paths.isEmpty()}, {"mo2Run", QJsonArray::fromStringList(paths)}, {"windowLocked", locked},
        {"processScanComplete", complete}, {"heldByUnknown", found.isEmpty() && (locked || !paths.isEmpty())}};
}

QJsonValue refusal(const QJsonValue& value, const QString& key, const Catalog& messages) {
    if (value.isNull()) return QJsonValue::Null;
    const auto busy = value.toObject();
    QString why;
    if (!busy.value("app").toString().isEmpty())
        why = messages("busy.why", {{"app", busy.value("app").toString()}});
    else if (!busy.value("processScanComplete").toBool()) why = messages("busy.whyProcessScan");
    else {
        QStringList paths;
        for (const auto& name : busy.value("mo2Run").toArray()) paths.append(name.toString());
        why = messages("busy.whyUnknown", {{"run", paths.isEmpty() ? "-" : paths.join(", ")}});
    }
    return QJsonObject{{"applied", false}, {"busy", true}, {"running", busy}, {"blocked", messages(key)}, {"why", why}};
}

QJsonObject pingHost(MOBase::IOrganizer& host, QMainWindow* window, HostSignals& hooks) {
    const auto* game = host.managedGame();
    const auto executable = game ? QFileInfo(game->binaryName()).fileName() : QString{};
    const auto busy = hooks.busy(executable, window);
    return {{"ok", game != nullptr}, {"mainThread", "ok"}, {"profile", host.profileName()},
            {"game", game ? game->gameShortName() : QString{}}, {"mo2Version", host.appVersion().displayString()},
            {"modsPath", host.modsPath()}, {"overwrite", host.overwritePath()}, {"downloads", host.downloadsPath()},
            {"busy", busy}, {"busyKnown", !executable.isEmpty() &&
                (busy.isNull() || busy.toObject().value("processScanComplete").toBool())}};
}

QJsonObject hostRoots(MOBase::IOrganizer& host, const QString& mode) {
    const auto data = QCoreApplication::instance()->property("dataPath").toString();
    if (host.profilePath().isEmpty()) throw std::invalid_argument("MO2 profile unavailable");
    QJsonObject roots{{"instance", local(data.isEmpty() ? host.basePath() : data)},
        {"profiles", local(QFileInfo(host.profilePath()).absolutePath())},
        {"mods", local(host.modsPath())}, {"overwrite", local(host.overwritePath())}};
    if (auto* game = host.managedGame()) roots.insert("game", local(game->gameDirectory().absolutePath()));
    if (mode == "downloads") roots.insert("downloads", local(host.downloadsPath()));
    return roots;
}
}
