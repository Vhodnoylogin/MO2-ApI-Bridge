#include "organizer_read.h"
#include "change.h"
#include "mod_observation.h"
#include "organizer_lists.h"
#include "host_files.h"
#include <imodinterface.h>
#include <iprofile.h>
#include "plugin_graph.h"
#include "local_input.h"
#include "image_info.h"
#include "text.h"
#include <imodlist.h>
#include <imoinfo.h>
#include <ipluginlist.h>
#include <QtConcurrent/QtConcurrentRun>
#include <QCoreApplication>
#include <QDir>
#include <QJsonArray>
#include <QJsonDocument>
#include <QThread>
#include <algorithm>
#include <stdexcept>

namespace bridge {
namespace {
void onMain() {
    if (!QCoreApplication::instance() || QThread::currentThread() != QCoreApplication::instance()->thread())
        throw std::runtime_error("Organizer access requires the Qt application thread");
}

struct Sample {
    QJsonObject state;
    QJsonArray files;
};

struct Hash {
    QString status = "file-unreadable";
    QJsonValue digest = QJsonValue::Null;
    research::FileStamp stamp{};
    QJsonObject pe;
    QString peError;
};
using Digests = QHash<QString, Hash>;

research::FileStamp stamp(const QString& path) {
    const auto slash = path.lastIndexOf('\\');
    if (slash < 2) throw std::runtime_error("Invalid physical path");
    return research::LocalFolder(path.left(qMax<qsizetype>(slash, 3))).stamp(path.mid(slash + 1));
}

Digests hashes(const QJsonArray& files, qint64 budget, int timeoutMs, bool dll) {
    const QDeadlineTimer deadline(timeoutMs, Qt::PreciseTimer);
    Digests records;
    for (const auto& file : files) {
        const auto row = file.toObject();
        if (row.value("status") != "loose-file") continue;
        const auto path = QDir::toNativeSeparators(row.value("real").toString());
        if (records.contains(path)) continue;
        auto& result = records[path];
        if (deadline.hasExpired()) {
            result.status = "time-limit";
            continue;
        }
        try {
            result.stamp = stamp(path);
            if (!result.stamp.regular) result.status = "not-regular-file";
            else if (result.stamp.size > budget) result.status = "byte-limit";
            else {
                budget -= result.stamp.size;
                QByteArray data;
                result.digest = research::verifiedDigest(path, result.stamp, deadline, dll ? &data : nullptr);
                result.status = "verified";
                if (dll) {
                    try { result.pe = image::headers(data); }
                    catch (const std::invalid_argument& e) { result.peError = QString::fromUtf8(e.what()); }
                }
            }
        } catch (const std::exception&) {
            result.status = deadline.hasExpired() ? "time-limit" : "file-unreadable";
        }
    }
    return records;
}

QJsonObject verified(const Sample& before, const Sample& after, const Digests& records) {
    const bool moved = before.files != after.files;
    const bool diverged = moved || before.state != after.state;
    QJsonObject snapshot{
        {"state", diverged ? "diverged" : "no-observed-divergence"}, {"nativeAtomic", false},
        {"diskAtomic", false}, {"externalWritersTracked", false}, {"unobservedIntermediateChangesPossible", true},
        {"mappingRechecked", true}, {"observations", QJsonObject{{"before", before.state}, {"after", after.state}}}};
    if (moved) snapshot.insert("reason", "native-mapping-changed");
    QJsonArray files;
    bool complete = !diverged;
    for (const auto& file : before.files) {
        auto row = file.toObject();
        if (diverged) row.insert("status", "snapshot-diverged");
        else if (row.value("status") == "loose-file") {
            const auto path = QDir::toNativeSeparators(row.value("real").toString());
            const auto hash = records.value(path);
            bool changed = false;
            if (hash.status == "verified") {
                try { changed = stamp(path) != hash.stamp; }
                catch (const std::exception&) { changed = true; }
            }
            row.insert("status", changed ? "file-changed" : hash.status);
            if (!changed && hash.status == "verified") {
                row.insert("sha256", hash.digest);
                if (!hash.pe.isEmpty()) row.insert("pe", hash.pe);
                if (!hash.peError.isEmpty()) {
                    row.insert("peError", hash.peError);
                    complete = false;
                }
            }
        }
        if (row.value("status") != "verified" && row.value("status") != "not-found") complete = false;
        files.append(row);
    }
    return {{"profile", before.state.value("profile")}, {"snapshot", snapshot}, {"complete", complete},
            {"count", qint64(files.size())}, {"files", files}};
}
}

OrganizerRead::OrganizerRead(MOBase::IOrganizer& organizer, QString instanceId, QString serverBootId,
                             Mutation sampleMutation, QObject* parent)
    : QObject(parent), host(organizer), instance(std::move(instanceId)), boot(std::move(serverBootId)),
      mutation(std::move(sampleMutation)) {
    pool.setMaxThreadCount(1);
}

QFuture<QJsonObject> OrganizerRead::query(const QString& path, const QJsonObject& args, const Catalog& messages,
                                           const QJsonObject& config) {
    onMain();
    const auto current = host.profileName();
    if (path == "/profiles" || path == "/profile") {
        const auto root = QFileInfo(host.profilePath()).absolutePath();
        if (path == "/profiles")
            return QtConcurrent::run(&pool, [root, current] {
                return QJsonObject{{"current", current}, {"profiles", QJsonArray::fromStringList(disk::profileNames(root))},
                                   {"path", QDir::toNativeSeparators(root)}};
            });
        const auto target = args.contains("name") ? disk::profileName(args.value("name").toString(), messages) : current;
        if (research::folded(target) == research::folded(current)) {
            const auto* p = host.profile();
            if (!p || p->name() != current) throw std::invalid_argument("Profile or Bridge state changed");
            return QtFuture::makeReadyValueFuture(QJsonObject{{"profile", current}, {"current", true}, {"source", "MO2"},
                {"localSaves", p->localSavesEnabled()}, {"localSettings", p->localSettingsEnabled()}});
        }
        return QtConcurrent::run(&pool, [root, target, messages] {
            const auto name = disk::selectedProfile(root, target, messages);
            auto row = disk::profileFlags(root, name);
            row.insert("profile", name);
            row.insert("source", "settings.ini");
            row.insert("current", false);
            return row;
        });
    }
    if (path == "/vfsexport") return exportFiles(args, messages, config);
    if (path == "/overwrite")
        return QtConcurrent::run(&pool, [root = host.overwritePath()] { return disk::overwrite(root); });
    if (path == "/mod") {
        const auto capture = inventory::card(host, instance, boot, inventory::modName(args, messages), false, messages, config);
        return QtConcurrent::run(&pool, [capture, limit = config.value("listLimit").toInt(200)] { return capture.read(limit); });
    }
    if (path == "/analyze" || path == "/mod/conflicts") return analyze(args, messages, config, path == "/mod/conflicts");
    if (path == "/analyze/paths") return analyzePaths(args, messages);
    if (path == "/mod/files") {
        const auto name = args.value("name").toString();
        if (name.isEmpty()) throw std::invalid_argument(messages("err.needName").toStdString());
        const auto root = inventory::requireMod(host, name, messages)->absolutePath();
        auto folder = args.value("path").toString();
        if (folder == ".") folder.clear();
        if (!folder.isEmpty()) folder = disk::member(folder, messages);
        const int limit = config.value("listLimit").toInt(200);
        return QtConcurrent::run(&pool, [root, current, name, folder, args, limit] {
            return disk::page(root, current, name, folder, args, limit);
        }).then(this, [this, name, root, messages](const QJsonObject& result) {
            if (inventory::requireMod(host, name, messages)->absolutePath() != root)
                throw std::invalid_argument("Profile or mod changed");
            return result;
        });
    }
    if (path == "/snapshot/diff")
        return QtConcurrent::run(&pool, [args] { return changes(args); });
    if (path == "/mods" || path == "/plugins")
        return QtFuture::makeReadyValueFuture(inventory::list(host, path, args, messages));
    if (path == "/dependencies" || path == "/diagnostics")
        return QtFuture::makeReadyValueFuture(inventory::links(host, args, messages, path == "/diagnostics"));
    if (path == "/vfs" || path == "/origins" || path == "/resolve")
        return QtFuture::makeReadyValueFuture(inventory::files(host, path, args, messages));
    throw std::invalid_argument("Unknown organizer read");
}

QJsonObject OrganizerRead::snapshot() const {
    onMain();
    return {{"schema", 1}, {"instanceId", instance}, {"profile", host.profileName()}, {"atomic", false},
            {"mods", inventory::mods(*host.modList(), false)}, {"plugins", inventory::plugins(host)}};
}

QJsonObject OrganizerRead::order() const {
    onMain();
    const auto modOrder = inventory::mods(*host.modList(), true);
    auto& list = *host.pluginList();
    auto names = list.pluginNames();
    std::sort(names.begin(), names.end(), unicodeLess);
    QJsonArray pluginOrder;
    for (const auto& name : std::as_const(names))
        pluginOrder.append(QJsonArray{name, inventory::active(list, name), list.priority(name), list.loadOrder(name)});
    return {{"serverBootId", boot}, {"instanceId", instance}, {"profile", host.profileName()},
            {"profilePath", QDir::toNativeSeparators(QDir::cleanPath(host.profilePath()))},
            {"modCount", qint64(modOrder.size())}, {"modOrderSha256", inventory::orderDigest(modOrder)},
            {"pluginCount", qint64(pluginOrder.size())}, {"pluginOrderSha256", inventory::orderDigest(pluginOrder)},
            {"bridgeMutation", mutation()}};
}

QStringList OrganizerRead::paths(const QJsonObject& body, const Change* writer) const {
    onMain();
    if (writer) writer->check();
    const auto items = body.value("paths").toArray();
    if (items.isEmpty() || items.size() > 256 || body.value("expectedServerBootId") != boot ||
        body.value("expectedInstance") != instance || body.value("expectedProfile") != host.profileName() ||
        mutation().value("active") != (writer != nullptr))
        throw std::runtime_error("Unexpected VFS target, batch or mutation");
    QStringList result;
    for (const auto& item : items) {
        const auto path = item.toString().replace('\\', '/');
        if (path.toUtf8().size() > 1024) throw std::runtime_error("Oversized VFS path");
        if (!research::validMember(path)) throw std::runtime_error("Invalid VFS path");
        result.append(path);
    }
    return result;
}

QJsonArray OrganizerRead::sample(const QStringList& names) const {
    onMain();
    QHash<QString, QJsonObject> rows;
    QHash<QString, QHash<QString, QStringList>> directories;
    for (const auto& path : names) {
        if (rows.contains(path)) continue;
        auto& row = rows[path];
        row = {{"path", path}, {"status", "native-unavailable"}, {"origins", QJsonValue::Null},
               {"winner", QJsonValue::Null}, {"real", QJsonValue::Null}, {"archive", QJsonValue::Null},
               {"sha256", QJsonValue::Null}};
        try {
            const auto origins = host.getFileOrigins(path);
            row.insert("origins", QJsonArray::fromStringList(origins));
            if (!origins.isEmpty()) row.insert("winner", origins.first());
            const auto real = host.resolvePath(path);
            if (origins.isEmpty() && real.isEmpty()) row.insert("status", "not-found");
            else if (!origins.isEmpty() && QDir::isAbsolutePath(real)) {
                const auto slash = path.lastIndexOf('/');
                directories[slash < 0 ? QStringLiteral(".") : path.left(slash)][real].append(path);
            }
        } catch (...) {} // Preserve native-unavailable, never infer absence.
    }
    // Never open a synthetic archive-member path returned by resolvePath.
    for (auto dir = directories.cbegin(); dir != directories.cend(); ++dir) {
        const auto& wanted = dir.value();
        try {
            const auto items = host.findFileInfos(dir.key(), [&wanted](const auto& info) {
                return wanted.contains(info.filePath);
            });
            QHash<QString, qsizetype> counts;
            for (const auto& info : items) ++counts[info.filePath];
            for (const auto& info : items) {
                if (counts.value(info.filePath) != 1) continue;
                for (const auto& name : wanted.value(info.filePath)) {
                    auto& row = rows[name];
                    if (row.value("origins") != QJsonArray::fromStringList(info.origins)) continue;
                    if (!info.archive.isEmpty()) {
                        row.insert("archive", info.archive);
                        row.insert("status", "archive-member");
                    } else {
                        row.insert("real", info.filePath);
                        row.insert("status", "loose-file");
                    }
                }
            }
        } catch (...) {} // Unavailable is retained for the entire directory.
    }
    QJsonArray result;
    for (const auto& path : names) result.append(rows.value(path));
    return result;
}

QJsonObject OrganizerRead::lookup(const QJsonObject& body) const {
    const auto names = paths(body);
    QJsonArray files;
    if (body.contains("fields")) {
        if (body.value("fields") != QJsonArray{"origins"})
            throw std::invalid_argument("Only fields=[\"origins\"] or the full default are supported");
        QHash<QString, QJsonObject> rows;
        for (const auto& name : names) {
            if (!rows.contains(name)) rows.insert(name, inventory::origins(host, name));
            files.append(rows.value(name));
        }
    } else files = sample(names);
    bool complete = true;
    for (const auto& row : files) if (row.toObject().value("status") == "native-unavailable") complete = false;
    return {{"profile", host.profileName()}, {"count", qint64(files.size())}, {"files", files},
            {"mappingRechecked", false}, {"complete", complete}};
}

QFuture<QJsonObject> OrganizerRead::verify(const QJsonObject& body, qint64 budget, int timeoutMs, bool dll,
                                          const Change* writer) {
    const auto names = paths(body, writer);
    if (dll) budget = qMin(budget, image::MaxBytes);
    if (!inFlight.expired()) {
        auto evidence = inventory::evidence({{"before", QJsonValue::Null}, {"after", QJsonValue::Null}});
        evidence.insert("mappingRechecked", false);
        evidence.insert("reason", "verification-in-progress");
        QJsonArray files;
        for (const auto& name : names)
            files.append(QJsonObject{{"path", name}, {"status", "not-run"}, {"origins", QJsonValue::Null},
                {"winner", QJsonValue::Null}, {"real", QJsonValue::Null}, {"archive", QJsonValue::Null},
                {"sha256", QJsonValue::Null}});
        return QtFuture::makeReadyValueFuture(QJsonObject{{"profile", QJsonValue::Null}, {"count", names.size()},
            {"files", files}, {"snapshot", evidence}, {"complete", false}});
    }
    const auto lease = std::make_shared<bool>(true);
    inFlight = lease;
    const Sample before{order(), sample(names)};
    return QtConcurrent::run(&pool, [files = before.files, budget, timeoutMs, dll] {
        return hashes(files, budget, timeoutMs, dll);
    }).then(this, [this, names, before, lease](const Digests& records) {
        const Sample after{order(), sample(names)};
        return QtConcurrent::run(&pool, [before, after, records, lease] { return verified(before, after, records); });
    }).unwrap();
}
}
