#include "launch_registry.h"
#include "skyrim_executables.h"
#include <QDir>
#include <QCoreApplication>
#include <QFileInfo>
#include <QtConcurrent/QtConcurrentRun>

namespace bridge::process {
namespace {
QString loaderFor(const QString& game) {
    for (const auto& entry : {skyrim::LE, skyrim::SE, skyrim::VR})
        if (!game.compare(entry.game, Qt::CaseInsensitive)) return entry.loader;
    return {};
}

QString imageName(const QString& path) { return QFileInfo(path).fileName().toLower(); }
QJsonValue optional(const QJsonObject& row, const QString& key) {
    return row.contains(key) ? row.value(key) : QJsonValue::Null;
}
Reference classify(Reference pin, const Target& target) {
    pin.role = target.role(pin.identity.path);
    if (pin.role.isEmpty()) pin.role = "tool";
    return pin;
}

void outcome(QJsonObject& result, QJsonArray games) {
    QJsonValue alive = games.isEmpty() ? QJsonValue(QJsonValue::Null) : QJsonValue(false);
    for (const auto& card : games) {
        const auto a = card.toObject().value("alive");
        if (a == true) { alive = true; break; }
        if (a != false) alive = QJsonValue::Null;
    }
    const auto code = games.size() == 1 ? games.first().toObject().value("exit") : QJsonValue::Null;
    result.insert("gameAlive", alive);
    result.insert("gameExit", code);
    result.insert("gameExitStatus", code.isDouble() ? "observed" : alive == true ? "running" : "unknown");
}

int setting(const QJsonObject& values, const QString& key, int fallback, int high, int scale = 1) {
    const auto number = values.value(key).toVariant().toDouble();
    return number > 0 && number <= high ? qMax(1, int(number * scale)) : fallback * scale;
}
struct Wait final {
    QPromise<QJsonObject> result;
    MutationGate::Hold hold;
    std::shared_ptr<Launch> entry;
    QJsonObject request;
    QDeadlineTimer deadline;
    static void tick(QObject* context, const std::shared_ptr<Wait>& w) {
        const auto alive = w->entry->root.alive();
        if (alive != true || w->deadline.hasExpired()) {
            w->hold->waitingForProcess = false;
            w->result.addResult(w->entry->reply(w->request, true));
            w->result.finish();
            return;
        }
        QTimer::singleShot(int(qBound(1LL, w->deadline.remainingTime(), 50LL)), Qt::PreciseTimer,
                           context, [context, w] { tick(context, w); });
    }
};
}

Target::Target(QString binary, const QString& directory) : game(imageName(binary)), loader(loaderFor(game)) {
    if (game.isEmpty()) return;
    if (loader.isEmpty()) images.insert(game, {});
    else if (QDir::isAbsolutePath(directory))
        for (const auto& name : {game, loader})
            images.insert(name, QDir::toNativeSeparators(QDir::cleanPath(QDir(directory).filePath(name))));
}
QString Target::role(const QString& image) const {
    const auto name = imageName(image);
    const auto found = images.constFind(name);
    if (found == images.cend() || (!found->isEmpty() && found->compare(image, Qt::CaseInsensitive))) return {};
    return name == loader ? "loader" : "game";
}

Launch::Launch(Target expected, Reference pin, const QString& key, const QString& binary,
               const QString& record, const QJsonObject& body, int maximum, int durationMs)
    : target(std::move(expected)), metadata{{"operationRecordId", record}, {"operationId", optional(body, "operationId")},
          {"callerRunId", optional(body, "callerRunId")}, {"key", key}, {"pid", qint64(pin.identity.pid)},
          {"serverBootId", key.section(":p", 0, 0)}, {"instanceId", optional(body, "expectedInstance")},
          {"profile", optional(body, "expectedProfile")}, {"leaseId", optional(body, "leaseId")},
          {"what", QFileInfo(binary).fileName()}}, limit(maximum), deadline(durationMs),
      root(classify(std::move(pin), target)) {}

bool Launch::watching() const {
    QMutexLocker guard(&lock);
    return !sealed && root.identity.known() && !target.images.isEmpty() && children.size() < limit && !deadline.hasExpired();
}
void Launch::refresh() {
    QMutexLocker guard(&lock);
    if (sealed || sampling || !root.identity.known() || target.images.isEmpty() || children.size() >= limit) return;
    sampling = true;
    auto parents = children;
    parents.prepend(root);
    guard.unlock();
    auto fresh = discover(parents, target.images, limit - int(parents.size()) + 1);
    guard.relock();
    for (auto& child : fresh) {
        child.role = target.role(child.identity.path);
        if (!child.role.isEmpty()) children.append(std::move(child));
    }
    sampling = false;
}

// The loader can exit long before the game. Keep every retained handle
// authoritative. A process name disappearing alone cannot start a sort.
qint64 Launch::confirmedExit(bool seal) {
    QMutexLocker guard(&lock);
    // A concurrent discovery pass must finish before sealing. Reading
    // the last complete sample must not keep resetting the idle deadline.
    if (seal && sampling) return 0;
    if (children.size() >= limit || target.role(root.identity.path).isEmpty()) return -1;
    auto family = children;
    family.prepend(root);
    qint64 result = 0;
    for (const auto& item : family) {
        const auto alive = item.alive();
        if (alive == true) return 0;
        const auto final = item.observe();
        if (alive != false || !final.same(item.identity) || final.exited < final.born) return -1;
        result = qMax(result, final.exited);
    }
    if (seal) sealed = true;
    return result;
}

Identity Launch::exitedGame() const {
    QMutexLocker guard(&lock);
    if (!sealed) return {};
    Identity result;
    for (const auto& child : children) {
        if (child.role != "game") continue;
        if (result.known()) return {}; // No unambiguous writer.
        result = child.observe();
        if (!result.same(child.identity) || result.exited <= result.born) return {};
    }
    return result;
}

void Launch::recordSort(const QJsonObject& receipt) {
    QMutexLocker guard(&lock);
    sortReceipt = receipt;
}

QJsonObject Launch::snapshot() const {
    QMutexLocker guard(&lock);
    const auto retained = children;
    const auto receipt = sortReceipt;
    guard.unlock();
    auto out = metadata;
    if (!receipt.isEmpty()) out.insert("fileWatchdog", receipt);
    QJsonArray games, loadersFound;
    const auto role = target.role(root.identity.path);
    const auto card = root.card(!role.isEmpty());
    if (role == "loader" && card.isObject()) loadersFound.append(card);
    for (const auto& child : retained) {
        const auto item = child.card(true);
        if (item.isObject()) (child.role == "game" ? games : loadersFound).append(item);
    }
    out.insert("alive", (card.isObject() ? card.toObject().value("alive") : root.alive()) == true);
    out.insert("exit", card.isObject() ? card.toObject().value("exit") : root.exitCode());
    out.insert("process", card);
    out.insert("gameChildren", games);
    out.insert("skseLoaders", loadersFound);
    if (role == "game" && card.isObject()) games.prepend(card);
    outcome(out, games);
    return out;
}
QJsonObject Launch::reply(const QJsonObject& request, bool waited) const {
    auto result = snapshot();
    result.remove("what");
    result.remove("alive");
    if (!waited) result.remove("exit");
    else result.insert("waitedBy", "WaitForSingleObject");
    for (const auto* key : {"binary", "args", "argv"})
        if (request.contains(key)) result.insert(key, request.value(key));
    result.insert("started", bool(root.handle));
    result.insert("processHandleOwned", bool(root.handle));
    if (!root.handle) {
        result.insert("applied", false);
        result.insert("reason", "nativeStartUnconfirmed");
    }
    return result;
}

Registry::Registry(const QJsonObject& settings, QObject* parent)
    : QObject(parent), limit(setting(settings, "launchObservedProcessesLimit", 16, 128)),
      duration(setting(settings, "launchDiscoverySec", 20, 300, 1000)) {
    observer.setInterval(setting(settings, "launchDiscoveryPollMs", 125, 5000));
    connect(&observer, &QTimer::timeout, this, &Registry::poll);
}
void Registry::poll() {
    if (observing.isRunning()) return;
    QList<Entry> jobs;
    for (const auto& entry : std::as_const(entries)) if (entry->watching()) jobs.append(entry);
    if (jobs.isEmpty()) { observer.stop(); return; }
    observing = QtConcurrent::run([jobs] {
        for (const auto& entry : jobs) entry->refresh();
    });
    if (!observer.isActive()) observer.start();
}
QFuture<QJsonObject> Registry::retain(const Change& change, const QJsonObject& request, Target target, Reference root,
                                     const std::function<void(const Entry&)>& retained) {
    const auto key = change.boot + ":p" + QString::number(entries.size() + 1);
    auto binding = change.args;
    binding.insert("expectedInstance", change.instance);
    binding.insert("expectedProfile", change.profile);
    auto entry = std::make_shared<Launch>(std::move(target), std::move(root), key, request.value("binary").toString(),
                                          change.record->id, binding, limit, duration);
    entries.insert(key, entry);
    change.record->attachLaunch([entry] { return entry->snapshot(); });
    if (retained) retained(entry);
    if (entry->watching()) poll();
    if (!request.value("wait").toBool() || !entry->root.handle)
        return QtFuture::makeReadyValueFuture(entry->reply(request, false));
    auto wait = std::make_shared<Wait>();
    wait->entry = entry;
    wait->request = request;
    wait->hold = change.lease;
    wait->deadline = QDeadlineTimer(qint64(request.value("timeout").toDouble() * 1000.), Qt::PreciseTimer);
    auto result = wait->result.future();
    wait->result.start();
    change.record->stage("waitingForProcess");
    change.lease->waitingForProcess = true;
    Wait::tick(this, wait);
    return result;
}
QFuture<QJsonObject> Registry::read(const QString& boot, const QStringList& pending, const QJsonValue& busy) const {
    const auto all = entries.values();
    return QtConcurrent::run([all, boot, pending, busy] {
        QJsonArray rows;
        int running = 0;
        for (const auto& entry : all) {
            if (entry->root.alive() == true) entry->refresh();
            const auto item = entry->snapshot();
            if (item.value("alive") == true) ++running;
            rows.append(item);
        }
        return QJsonObject{{"procs", rows}, {"running", running}, {"launchedByMO2", QJsonArray::fromStringList(pending)},
                           {"busy", busy}, {"serverBootId", boot}};
    });
}
// A loader can exit while the game is still running. Never reduce a missing
// handle or a failed wait to "idle", even when a process scan was empty.
QJsonValue Launch::active() const {
    QMutexLocker guard(&lock);
    auto state = root.alive();
    for (const auto& child : children) {
        if (state == true) return true;
        const auto alive = child.alive();
        if (alive != false) state = alive;
    }
    return state;
}

QJsonValue Registry::active() const {
    QJsonValue state = false;
    for (const auto& entry : entries) {
        const auto alive = entry->active();
        if (alive == true) return true;
        if (alive != false) state = QJsonValue::Null;
    }
    return state;
}

bool Registry::owns(quint32 pid, const QJsonObject& body) const {
    if (body.contains("key")) {
        const auto pin = find(body.value("key").toString());
        return pin.identity.pid == pid && pin.liveIdentity();
    }
    if (qint64(pid) == QCoreApplication::applicationPid()) return true;
    for (const auto& entry : entries)
        if (entry->root.identity.pid == pid && entry->root.liveIdentity()) return true;
    return false;
}

Reference Registry::find(const QString& key) const {
    const auto entry = entries.value(key);
    return entry ? entry->root : Reference{};
}
}
