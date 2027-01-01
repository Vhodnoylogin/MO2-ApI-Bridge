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
#include "process_tree.h"

namespace bridge {
namespace {
QString local(QString path) { return QDir::toNativeSeparators(QDir::cleanPath(path)); }

template<typename T> QStringList keys(const T& states) {
    QStringList result;
    for (const auto& item : states) result.append(item.first);
    return result;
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
    bind("onRefreshed", [&] {
        const bool registered = plugins && plugins->onRefreshed([add, self] {
            if (self) self->refresh.refreshed();
            add("plugins.refreshed");
        });
        refresh.connected(registered);
        return registered;
    });
    bind("onProfileChanged", [&] { return host.onProfileChanged(
        [add, self](MOBase::IProfile*, MOBase::IProfile*) {
            if (self) ++self->runEpoch;
            add("profiles.changed");
        }); });
    bind("onProfileCreated", [&] { return host.onProfileCreated(
        [add](MOBase::IProfile*) { add("profiles.created"); }); });
    bind("onProfileRemoved", [&] { return host.onProfileRemoved(
        [add](const QString& name) { add("profiles.removed", {name}); }); });
    bind("onProfileRenamed", [&] { return host.onProfileRenamed(
        [add](MOBase::IProfile*, const QString& old, const QString& name) { add("profiles.renamed", {old, name}); }); });
    const bool begins = host.onAboutToRun([self](const QString& path) {
        if (self) {
            QMutexLocker guard(&self->lock);
            auto& item = self->launched[path];
            ++self->runEpoch;
            ++item.count;
            item.mine = item.mine && self->starting;
            ++self->revision;
        }
        return true;
    });
    const bool ends = host.onFinishedRun([self](const QString& path, unsigned int) {
        if (self) {
            QMutexLocker guard(&self->lock);
            if (--self->launched[path].count <= 0) self->launched.remove(path);
            ++self->runEpoch;
            ++self->revision;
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
    ++runEpoch;
    ++revision;
}

void* HostSignals::start(MOBase::IOrganizer& host, const QString& binary, const QStringList& args, const QString& cwd) {
    auto flag = [this](bool value) {
        QMutexLocker guard(&lock);
        if (value && starting) throw std::invalid_argument("Nested MO2 dispatch");
        ++revision;
        starting = value;
    };
    flag(true);
    try {
        auto handle = host.startApplication(binary, args, cwd);
        flag(false);
        return handle;
    } catch (...) {
        flag(false);
        throw;
    }
}

QJsonValue HostSignals::busy(const QString& game, QMainWindow* window) {
    QMutexLocker guard(&lock);
    auto paths = launched.keys();
    const auto before = revision;
    guard.unlock();
    QSet<QString> names{game.toLower()};
    for (const auto& name : paths) names.insert(QFileInfo(name).fileName().toLower());
    QMap<quint32, QString> found;
    process::Table rows;
    bool complete = process::snapshot(rows) && observedRuns;
    for (auto it = rows.cbegin(); it != rows.cend(); ++it)
        if (names.contains(it->name)) found.insert(it.key(), it->name);
    guard.relock();
    // A complete scan may retire *our* missed finish callback. A mixed or
    // foreign record requires MO2's own callback or an explicit UI reset.
    complete = complete && !starting && revision == before;
    if (complete) for (const auto& path : std::as_const(paths)) {
        if (launched.value(path).mine && !found.values().contains(QFileInfo(path).fileName().toLower())) {
            launched.remove(path);
            ++revision;
        }
    }
    paths = launched.keys();
    guard.unlock();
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
