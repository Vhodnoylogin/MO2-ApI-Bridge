#include "mod_observation.h"
#include "organizer_lists.h"
#include "path_analysis.h"
#include "profile_saves.h"
#include "text.h"
#include <ipluginlist.h>
#include <QCoreApplication>
#include <QDir>
#include <QFileInfo>
#include <QEventLoop>
#include <QFile>
#include <QFutureWatcher>
#include <QSemaphore>
#include <QThread>
#include <QTimer>
#include <iostream>
#include <stdexcept>

namespace {
using namespace bridge::inventory;
void check(bool ok, const char* reason) {
    if (!ok) throw std::logic_error(reason);
}

// The adapter reads this interface directly. A sweep must not depend on the
// enumeration order supplied by the host or on any unrelated plugin metadata.
class Plugins final : public MOBase::IPluginList {
public:
    bool enabled = true, reverse = false, missing = false;
    int position = 3, load = 2;
    QStringList pluginNames() const override {
        return reverse ? QStringList{"A.esm", "B.esp"} : QStringList{"B.esp", "A.esm"};
    }
    PluginStates state(const QString& name) const override {
        if (name == "A.esm") return STATE_ACTIVE;
        return missing ? STATE_MISSING : enabled ? STATE_ACTIVE : STATE_INACTIVE;
    }
    int priority(const QString& name) const override { return name == "A.esm" ? 0 : position; }
    int loadOrder(const QString& name) const override { return name == "A.esm" ? 0 : load; }
    void setState(const QString&, PluginStates) override { throw std::logic_error("unexpected plugin call"); }
    bool setPriority(const QString&, int) override { throw std::logic_error("unexpected plugin call"); }
    void setLoadOrder(const QStringList&) override { throw std::logic_error("unexpected plugin call"); }
    bool isMaster(const QString&) const override { throw std::logic_error("unexpected plugin call"); }
    QStringList masters(const QString&) const override { throw std::logic_error("unexpected plugin call"); }
    QString origin(const QString&) const override { throw std::logic_error("unexpected plugin call"); }
    bool onRefreshed(const std::function<void()>&) override { throw std::logic_error("unexpected plugin call"); }
    bool onPluginMoved(const std::function<void(const QString&, int, int)>&) override { throw std::logic_error("unexpected plugin call"); }
    bool onPluginStateChanged(const std::function<void(const std::map<QString, PluginStates>&)>&) override { throw std::logic_error("unexpected plugin call"); }
    bool hasMasterExtension(const QString&) const override { throw std::logic_error("unexpected plugin call"); }
    bool hasLightExtension(const QString&) const override { throw std::logic_error("unexpected plugin call"); }
    bool isMasterFlagged(const QString&) const override { throw std::logic_error("unexpected plugin call"); }
    bool isMediumFlagged(const QString&) const override { throw std::logic_error("unexpected plugin call"); }
    bool isLightFlagged(const QString&) const override { throw std::logic_error("unexpected plugin call"); }
    bool hasNoRecords(const QString&) const override { throw std::logic_error("unexpected plugin call"); }
};

struct Model {
    Plugins plugins;
    QString root;
    int captures = 0;
    QString profile = "current", mods = "order";
    int generation = 1;
    QJsonArray origins{"Pack", "Base"};
    PathSample observe(bool initial, const QStringList& names) {
        check(QThread::currentThread() == QCoreApplication::instance()->thread(), "host access off Qt");
        check(initial == (captures++ == 0), "unexpected sampling order");
        const auto order = pluginOrder(plugins);
        QJsonObject state{{"profile", profile}, {"target", QJsonObject{{"path", root}}},
                          {"modOrderSha256", mods}, {"pluginOrderSha256", orderDigest(order)},
                          {"pluginCount", order.size()}, {"bridgeMutation", QJsonObject{{"generation", generation}}}};
        QJsonObject providers;
        for (const auto& path : names) providers.insert(path, QJsonArray{});
        providers.insert(names.first(), origins);
        return {state, providers};
    }
};

QJsonObject collect(Model& model, const QStringList& names, std::function<void()> change = {}) {
    QEventLoop loop;
    QThreadPool pool;
    pool.setMaxThreadCount(1);
    QSemaphore gate;
    // Occupy the only disk slot. Mutate the input on Qt while the read waits.
    if (change) pool.start([&gate] { gate.tryAcquire(1, 5000); });
    const auto future = analyzeBatch(loop, pool, "Pack", names, [&](bool first) { return model.observe(first, names); });
    QFutureWatcher<QJsonObject> watcher;
    QObject::connect(&watcher, &QFutureWatcherBase::finished, &loop, &QEventLoop::quit);
    watcher.setFuture(future);
    QTimer heartbeat;
    int ticks = 0;
    bool changed = false;
    if (change) {
        QObject::connect(&heartbeat, &QTimer::timeout, &loop, [&] { ++ticks; });
        heartbeat.start(5);
        QTimer::singleShot(100, &loop, [&] { change(); changed = true; gate.release(); });
    }
    QTimer::singleShot(10000, &loop, &QEventLoop::quit);
    loop.exec();
    check(future.isFinished() && !future.isCanceled() && model.captures == 2, "missing second sample");
    check(!change || (changed && ticks > 0), "Qt stalled while waiting for disk");
    if (change) std::cout << " " << ticks;
    return future.result();
}

void put(const QString& path) {
    QFile file(path);
    check(file.open(QIODevice::WriteOnly | QIODevice::NewOnly) && file.write("one") == 3, "fixture file");
}

void scenarios(const QString& root) {
    const QString file = "meshes/Pack/путь.nif";
    QStringList names{file, "notfound", file};
    while (names.size() < 256) names.append("meshes/Pack/" + QString::number(names.size()));
    Model stable;
    stable.root = root;
    std::cout << "Qt ticks while the disk slot was unavailable:";
    const auto result = collect(stable, names, [&] { put(root + "/" + file); stable.plugins.reverse = true; });
    const auto rows = result.value("files").toArray();
    check(result.value("complete") == true && rows.size() == 256 && rows.at(0) == rows.at(2), "stable batch");
    check(rows.at(0).toObject().value("looseMember") == true && rows.at(1).toObject().value("looseMember") == false,
          "disk was sampled early or missing file not recognized");
    for (const auto scenario : {"profile", "mods", "generation", "active", "priority", "loadOrder",
                                "providers", "target", "missing"}) {
        Model moving;
        moving.root = root;
        const QString test = scenario;
        const auto report = collect(moving, names, [&] {
            if (test == "profile") moving.profile = "another";
            if (test == "mods") moving.mods += "2";
            if (test == "generation") ++moving.generation;
            if (test == "active") moving.plugins.enabled = false;
            if (test == "priority") ++moving.plugins.position;
            if (test == "loadOrder") ++moving.plugins.load;
            if (test == "providers") moving.origins = {"Base", "Pack"};
            if (test == "target") moving.root += "/changed";
            if (test == "missing") moving.plugins.missing = true;
        });
        const auto snapshot = report.value("snapshot").toObject();
        const bool failed = test == "missing";
        const auto batch = report.value("files").toArray();
        check(report.value("complete") == false && batch.size() == names.size(), "accepted stale result");
        check(snapshot.value("mappingRechecked") == !failed, "mapping confirmation");
        check(snapshot.value("state") == (failed ? "unknown" : "diverged"), "snapshot state");
        if (test == "providers") check(snapshot.value("reason") == "native-mapping-changed", "mapping mismatch");
        for (const auto& value : batch) {
            const auto row = value.toObject();
            check(row.value("status") == (failed ? "native-unavailable" : "snapshot-diverged"), "stale row");
            for (const auto* key : {"looseMember", "provider", "origins", "winner"})
                check(row.value(key).isNull(), "stale evidence leaked");
        }
    }
    std::cout << "\nStable 256, nine rejected batches, both host samples on Qt\n";
}

void savePaths(const QString& root) {
    using namespace bridge::environment;
    const auto pack = research::localPath(root);
    const auto outside = join(research::localPath(QFileInfo(root).dir().absolutePath()), "Outside");
    const auto origin = join(outside, "sub"), local = join(pack, "empty");
    const SaveSpec spec{"Pair", research::sha256("one"), research::sha256("one")};
    const auto ownId = research::LocalFolder(local).id();
    const auto outsideId = research::LocalFolder(join(outside, "empty")).id();
    const auto blocked = [&](const QString& source, const QString& target, research::DirectoryId id) {
        try { SaveFixture::stage(spec, source, target, id); }
        catch (const std::exception&) { return; }
        throw std::logic_error("Accepted a redirected or substituted save directory");
    };
    blocked(join(pack, "redirect/sub"), local, ownId);
    blocked(origin, join(pack, "redirect/empty"), outsideId);
    blocked(origin, local, outsideId);
    check(research::children(local).isEmpty() && research::children(join(outside, "empty")).isEmpty(),
          "A failed save request wrote through a junction");
    // The same pair works at the real path. The negative cases did not
    // merely reject missing data or the request itself.
    auto verified = SaveFixture::stage(spec, origin, local, ownId);
    verified.audit();
    verified.discard(verified.claim());
    check(research::children(local).isEmpty() && readFile(join(origin, "Pair.ess")) == "one" &&
          readFile(join(origin, "Pair.skse")) == "one", "Unexpected save return");
    std::cout << "Save pair rejects both sides of a junction and a mismatched folder identity\n";
}

void directories(const QString& root) {
    // "redirect" is a junction to a real mod directory with a "present" file.
    for (const auto& path : {root + "/missing", root + "/redirect", root + "/redirect/sub"}) {
        Model model;
        model.root = path;
        const auto row = collect(model, {"present"}).value("files").toArray().first().toObject();
        check(row.value("status") == "unknown" && row.value("looseMember").isNull(), "unverified root");
        check(row.value("provider") == true, "lost independent native evidence");
    }
    const auto longPath = QString("longsegment/").repeated(25);
    check(QDir().mkpath(root + "/" + longPath), "long path");
    put(root + "/" + longPath + "present");
    Model model;
    model.root = root;
    const QStringList names{"redirect/present", "redirect/sub/present", "redirect", "meshes/Pack/путь.nif/present",
                            "meshes/Pack/путь.nif", "meshes/absent/child", "meshes/Pack", longPath + "present",
                            "meshes/Pack/путь.nif", "meshes/Pack/absent"};
    const auto report = collect(model, names);
    check(report.value("complete") == false, "unverified links cannot count as complete");
    const auto rows = report.value("files").toArray();
    check(rows.size() == names.size(), "lost path");
    for (int i = 0; i != rows.size(); ++i) {
        const auto row = rows.at(i).toObject();
        const auto member = row.value("looseMember");
        check(row.value("path") == names.at(i), "order changed");
        check(i < 4 ? member.isNull() : member == (i == 4 || i == 7 || i == 8), "ancestry or membership");
        check(row.value("status") == (i < 4 ? "unknown" : "ok"), "wrong evidence level");
    }
    std::cout << "Missing, non-directory, redirected root/ancestor/leaf, Unicode and long paths OK\n";
}
}

int main(int argc, char** argv) {
    QCoreApplication app(argc, argv);
    try {
        check(argc == 2, "expected a disposable root");
        const auto root = app.arguments().at(1);
        check(QFileInfo(root + "/redirect").isJunction() && QFileInfo(root + "/redirect/sub/present").isFile(),
              "missing test junction");
        scenarios(root);
        directories(root);
        savePaths(root);
        return 0;
    } catch (const std::exception& e) { std::cerr << e.what() << '\n'; return 1; }
}
