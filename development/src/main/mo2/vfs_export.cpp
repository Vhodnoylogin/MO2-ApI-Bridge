#include "runtime_paths.h"
#include "host_signals.h"
#include "organizer_read.h"
#include "host_files.h"
#include "guarded_file.h"
#include "request_values.h"
#include "text.h"
#include <imoinfo.h>
#include <ifiletree.h>
#include <QDir>
#include <QFile>
#include <QFileInfo>
#include <QTimer>
#include <QPromise>
#include <QtConcurrent/QtConcurrentRun>
#include <cmath>

namespace bridge {
namespace {
struct Item {
    QString path, winner, archive, providers;
    bool reported = false;
};
void cell(QByteArray& csv, const QString& value, char end) {
    auto bytes = value.toUtf8();
    if (bytes.contains(';') || bytes.contains('"') || bytes.contains('\n') || bytes.contains('\r'))
        csv += '"' + bytes.replace("\"", "\"\"") + '"';
    else csv += bytes;
    csv += end;
}
void writeExport(const QString& directory, const QString& name, const QByteArray& output) {
    auto root = research::LocalFolder(directory.left(3));
    for (const auto& part : directory.mid(3).split('\\', Qt::SkipEmptyParts)) {
        if (!root.child(part).exists() && !QDir(root.path()).mkdir(part))
            throw std::runtime_error("Cannot create export directory");
        root = root.child(part);
        if (!root.exists()) throw std::runtime_error("Missing export directory");
    }
    const auto target = research::childPath(root.path(), name);
    if (QFileInfo::exists(target)) {
        const auto before = root.stamp(name);
        const auto hash = research::verifiedDigest(target, before, QDeadlineTimer(30000));
        files::Guard(target, before, hash).replace(output);
    } else {
        QFile file(target);
        if (!file.open(QIODevice::WriteOnly | QIODevice::NewOnly) ||
            file.write(output) != output.size() || !file.flush()) throw std::runtime_error("Cannot write VFS export");
    }
    if (research::verifiedDigest(target, root.stamp(name), QDeadlineTimer(30000)) != research::sha256(output))
        throw std::runtime_error("VFS export changed");
}

struct Export : std::enable_shared_from_this<Export> {
    QString profile, folder, out, how;
    QList<Item> rows;
    QSet<QString> visited;
    QStringList pending;
    int errorCount = 0, limit = 0;
    QJsonArray errors;
    QDeadlineTimer deadline;
    QPromise<bool> promise;
    std::function<bool()> current;
    std::function<void(Export&)> step;

    void error(const QString& phase, const QString& path, const std::exception& e) {
        ++errorCount;
        if (errors.size() < limit) errors.append(QJsonObject{{"phase", phase}, {"path", path},
                                                            {"error", QString::fromUtf8(e.what())}});
    }
    void add(const QString& name, const QStringList& origins, const QString& archive = {}, bool reported = false) {
        rows.append(Item{name, origins.value(0), archive, origins.join('|'), reported});
    }
    void walk(MOBase::IOrganizer& host) {
        const auto path = pending.takeLast();
        if (visited.contains(path.toLower())) return;
        visited.insert(path.toLower());
        const auto prefix = path == "." ? QString{} : path + '\\';
        try {
            for (const auto& entry : host.listDirectories(path == "." ? "" : path))
                if (research::validPart(entry)) pending.append(prefix + entry);
                else error("directories", path, std::runtime_error("Invalid directory name"));
        } catch (const std::exception& e) { error("directories", path, e); }
        try {
            const auto files = host.findFileInfos(path, [](const auto&) { return true; });
            for (const auto& file : files)
                add(prefix + QFileInfo(file.filePath).fileName(), file.origins, file.archive, true);
        } catch (const std::exception& e) { error("fileInfos", path, e); }
    }
    void tree(MOBase::IOrganizer& host) {
        try {
            const auto tree = host.virtualFileTree();
            if (!tree) throw std::runtime_error("MO2 returned no virtual tree");
            tree->walk([this](const QString& prefix, const auto& item) {
                if (!item->isDir()) pending.append(prefix + item->name());
                return MOBase::IFileTree::WalkReturn::CONTINUE;
            });
            std::reverse(pending.begin(), pending.end());
            how = "virtualFileTree";
        } catch (const std::exception& e) {
            how = "walk (fallback)";
            error("virtualFileTree", ".", e);
            pending = {"."};
        }
    }
    void tick(QObject* owner) {
        try {
            QDeadlineTimer slice(6, Qt::PreciseTimer);
            if (!current()) input::invalid("Profile or mutation changed during VFS export");
            do {
                if (deadline.hasExpired()) input::invalid("VFS export timed out");
                if (pending.isEmpty()) {
                    promise.addResult(true);
                    promise.finish();
                    return;
                }
                step(*this);
            } while (!slice.hasExpired());
            QTimer::singleShot(1, owner, [owner, job = shared_from_this()] { job->tick(owner); });
        } catch (...) {
            promise.setException(std::current_exception());
            promise.finish();
        }
    }
    QJsonObject publish() const {
        QByteArray csv("rel;winner;archive;providers\n");
        int unknown = 0, contested = 0, archived = 0;
        for (const auto& item : rows) {
            cell(csv, item.path, ';');
            cell(csv, item.winner, ';');
            cell(csv, item.archive, ';');
            cell(csv, item.providers, '\n');
            unknown += !item.reported;
            contested += item.providers.contains('|');
            archived += !item.archive.isEmpty();
        }
        const auto suffix = folder.isEmpty() ? QString{} : '-' + research::sha256(folder.toUtf8()).left(16);
        const auto name = "vfs-" + profile + suffix + ".csv";
        const auto path = research::childPath(out, name);
        writeExport(out, name, csv);
        const auto coverage = how == "virtualFileTree" || (unknown && unknown == rows.size()) ? "unknown" :
                              unknown ? "partial" : "reported";
        return {{"profile", profile}, {"files", rows.size()}, {"how", how}, {"path", folder.isEmpty() ? "." : folder},
                {"source", "observed"}, {"archiveOriginCoverage", coverage}, {"archiveOriginsUnknown", unknown},
                {"archiveInventoryComplete", QJsonValue::Null}, {"fromArchive", archived}, {"contested", contested},
                {"complete", !errorCount}, {"partial", errorCount > 0}, {"errorCount", errorCount}, {"errors", errors},
                {"csv", path}};
    }
};
}

QFuture<QJsonObject> OrganizerRead::exportFiles(const QJsonObject& args, const Catalog& messages, const QJsonObject& config) {
    auto job = std::make_shared<Export>();
    job->profile = host.profileName();
    if (!research::validPart(job->profile)) input::invalid("Invalid profile");
    job->limit = config.value("listLimit").toInt(200);
    const auto seconds = args.value("timeout").toVariant().toDouble();
    const auto budget = seconds ? seconds : config.value("timeouts").toObject().value("vfsExport").toInt(1800);
    if (!std::isfinite(budget) || budget <= 0 || budget > 86400) input::invalid("Invalid export timeout");
    job->deadline = QDeadlineTimer(qint64(budget * 1000));
    if (args.contains("path") && !args.value("path").isString()) input::invalid(messages("err.installFiles"));
    const auto folder = args.value("path").toString();
    if (folder != "." && !folder.isEmpty()) job->folder = QDir::toNativeSeparators(disk::member(folder, messages));
    auto out = args.value("outDir").toString();
    const auto plugins = runtime::pluginRoot();
    const auto roots = hostRoots(host, "downloads");
    if (out.isEmpty()) out = runtime::storage(plugins, false, roots).child("vfs-export").path();
    job->out = research::localPath(out);
    runtime::checkDestination(job->out, plugins, roots);
    const auto before = mutation();
    job->current = [this, before, profile = job->profile] {
        return !before.value("active").toBool() && mutation() == before && host.profileName() == profile;
    };
    if (job->folder.isEmpty() && !input::flag(args, "legacyWalk", messages)) job->tree(host);
    else {
        job->how = "walk";
        job->pending = {job->folder.isEmpty() ? "." : job->folder};
    }
    job->step = [this](Export& data) {
        if (data.how != "virtualFileTree") return data.walk(host);
        const auto path = data.pending.takeLast();
        try { data.add(path, host.getFileOrigins(path)); }
        catch (const std::exception& e) {
            data.error("origins", path, e);
            data.add(path, {});
        }
    };
    auto done = job->promise.future();
    job->promise.start();
    job->tick(this);
    return done.then(&pool, [job](bool) { return job->publish(); });
}
}
