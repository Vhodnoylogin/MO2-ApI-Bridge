#include "organizer_read.h"
#include "organizer_lists.h"
#include "mod_observation.h"
#include "host_files.h"
#include "path_analysis.h"
#include <imodinterface.h>
#include <imodlist.h>
#include <imoinfo.h>
#include <QDir>
#include <QPromise>
#include <QTimer>
#include <QtConcurrent/QtConcurrentRun>
#include <memory>
#include <stdexcept>

namespace bridge {
QFuture<QJsonObject> OrganizerRead::analyzePaths(const QJsonObject& args, const Catalog& messages) {
    const auto names = paths(args);
    const auto name = inventory::modName(args, messages);
    return inventory::analyzeBatch(*this, pool, name, names, [this, names, name, messages](bool initial) {
        // Share the VFS observation of mods, plugin activation, priority,
        // load order and mutation generation. Do not resolve paths on Qt.
        auto state = order();
        const auto* mod = initial ? inventory::requireMod(host, name, messages) : host.modList()->getMod(name);
        state.insert("mod", name);
        state.insert("modsPath", QDir::toNativeSeparators(QDir::cleanPath(host.modsPath())));
        state.insert("target", mod && mod->name() == name ? QJsonValue(inventory::target(host, name, mod)) : QJsonValue::Null);
        QJsonObject providers;
        for (const auto& path : names)
            if (!providers.contains(path)) providers.insert(path, inventory::origins(host, path).value("origins"));
        return inventory::PathSample{state, providers};
    });
}

namespace {
struct Analysis {
    QString name, root;
    QJsonObject epoch, before, after, extra;
    bool enabled, conflictsOnly, inventoryComplete;
    int limit, errorLimit;
    disk::Inventory tree;
    QJsonArray wins, losses, plugins;
    QStringList sample;
    qsizetype attempts = 0, succeeded = 0, contested = 0, won = 0;

    void scan(const QString& folder) {
        tree = disk::inventory(root, folder, errorLimit);
        inventoryComplete = !tree.failures;
        for (auto& path : tree.files) {
            path = QDir::toNativeSeparators(path);
            if (!conflictsOnly && (path.endsWith(".esp", Qt::CaseInsensitive) ||
                path.endsWith(".esl", Qt::CaseInsensitive) || path.endsWith(".esm", Qt::CaseInsensitive)))
                plugins.append(path);
        }
        if (!conflictsOnly) sample = tree.first(limit < 0 ? tree.files.size() + limit : limit);
    }

    bool batch(MOBase::IOrganizer& org, const OrganizerRead::Mutation& mutation) {
        if (!enabled || attempts >= tree.files.size()) return false;
        const auto profile = org.profileName();
        const auto current = mutation();
        if (before.value("profile") != profile || current != epoch || current.value("active") != false) {
            before.insert("bridgeMutation", epoch);
            extra.insert("collectionInterrupted", QJsonObject{{"profile", profile}, {"bridgeMutation", current}});
            tree.error("origins", tree.files.at(attempts), "Profile or Bridge state changed", errorLimit);
            return false;
        }
        const auto end = qMin(tree.files.size(), attempts + 256);
        for (; attempts < end; ++attempts) {
            const auto& rel = tree.files.at(attempts);
            const auto origins = inventory::origins(org, rel).value("origins");
            if (!origins.isArray()) {
                tree.error("origins", rel, "Native file origins unavailable", errorLimit);
                continue;
            }
            ++succeeded;
            const auto names = origins.toArray();
            if (names.size() < 2 || !names.contains(name)) continue;
            ++contested;
            const bool winner = names.first() == name;
            won += winner;
            auto& bucket = winner ? wins : losses;
            if (limit < 0 || bucket.size() < limit) bucket.append(QJsonObject{{"file", rel}, {"providers", origins}});
        }
        return attempts < tree.files.size();
    }

    QJsonObject result(const QJsonObject& latest, const QJsonObject& card) {
        if (limit < 0) {
            const auto tail = -qint64(limit);
            for (auto* bucket : {&wins, &losses})
                for (qint64 i = 0; i < tail && !bucket->isEmpty(); ++i) bucket->removeLast();
        }
        QJsonObject observations = extra;
        if (conflictsOnly || latest != epoch) before.insert("bridgeMutation", epoch);
        if (conflictsOnly) after.insert("bridgeMutation", latest);
        else {
            if (latest != epoch) observations.insert("finalBoundary", QJsonObject{{"bridgeMutation", latest}});
            const auto observed = card.value("snapshot").toObject().value("observations").toObject();
            observations.insert("cardBefore", observed.value("before").isUndefined() ? QJsonValue::Null : observed.value("before"));
            observations.insert("cardAfter", observed.value("after").isUndefined() ? QJsonValue::Null : observed.value("after"));
        }
        observations.insert("collectionBefore", before);
        observations.insert("collectionAfter", after);
        const auto snapshot = inventory::evidence(observations);
        const bool checked = enabled && !tree.failures;
        const bool complete = conflictsOnly ? checked && snapshot.value("state") == "no-observed-divergence" : !tree.failures;
        const QJsonObject conflicts{{"checked", enabled}, {"complete", checked}, {"contested", contested},
            {"attempted", attempts}, {"succeeded", succeeded}, {"failed", attempts - succeeded},
            {"winsCount", won}, {"losesCount", contested - won}, {"wins", wins}, {"loses", losses}};
        auto res = tree.diagnostics();
        res.insert("mod", name);
        res.insert("files", tree.files.size());
        res.insert("inventoryComplete", inventoryComplete);
        res.insert("conflicts", conflicts);
        res.insert("complete", complete);
        res.insert("partial", !complete);
        res.insert("snapshot", snapshot);
        if (conflictsOnly) res.insert("profile", before.value("profile"));
        else {
            res.insert("path", root);
            res.insert("plugins", plugins);
            res.insert("sample", QJsonArray::fromStringList(sample));
            res.insert("card", card);
        }
        return res;
    }
};

// Each timer is owned by the reader. Destroying it cancels the promise and all
// subsequent organizer access. Directory walking and receipt reads stay off Qt.
struct Collection : std::enable_shared_from_this<Collection> {
    std::shared_ptr<Analysis> job;
    QPromise<void> promise;
    void step(OrganizerRead* reader, MOBase::IOrganizer& host, OrganizerRead::Mutation mutation) {
        try {
            if (!promise.isCanceled() && job->batch(host, mutation)) {
                QTimer::singleShot(0, reader, [self = shared_from_this(), reader, &host, mutation] {
                    self->step(reader, host, mutation);
                });
                return;
            }
        } catch (...) { promise.setException(std::current_exception()); }
        promise.finish();
    }
};
}

QFuture<QJsonObject> OrganizerRead::analyze(const QJsonObject& args, const Catalog& messages, const QJsonObject& config,
                                           bool conflictsOnly) {
    auto job = std::make_shared<Analysis>();
    job->name = inventory::modName(args, messages);
    job->enabled = conflictsOnly || args.value("conflicts") != "0";
    job->conflictsOnly = conflictsOnly;
    job->limit = config.value("analyzeLimit").toInt(80);
    if (args.contains("limit")) {
        bool ok = false;
        job->limit = args.value("limit").toString().toInt(&ok);
        if (!ok) throw std::invalid_argument("Expected integer limit");
    }
    if (conflictsOnly && job->limit < 0) throw std::invalid_argument("Expected limit >= 0");
    job->errorLimit = config.value("listLimit").toInt(200);
    auto folder = conflictsOnly ? args.value("path").toString() : QString{};
    if (folder == ".") folder.clear();
    if (!folder.isEmpty()) folder = disk::member(folder, messages);
    job->epoch = mutation();
    job->before = inventory::identity(host, instance, boot, job->name, true, conflictsOnly, messages);
    if (job->before.value("target").isNull())
        throw std::invalid_argument(messages("err.noSuchMod", {{"mod", job->name}}).toStdString());
    job->root = job->before.value("target").toObject().value("path").toString();
    return QtConcurrent::run(&pool, [job, folder] { job->scan(folder); })
        .then(this, [this, job] {
            auto collection = std::make_shared<Collection>();
            collection->job = job;
            auto done = collection->promise.future();
            collection->promise.start();
            collection->step(this, host, mutation);
            return done;
        }).unwrap().then(this, [this, job, messages, config] {
            job->after = inventory::identity(host, instance, boot, job->name, true, job->conflictsOnly, messages);
            if (job->conflictsOnly) return QtFuture::makeReadyValueFuture(QJsonObject{});
            try {
                const auto card = inventory::card(host, instance, boot, job->name, true, messages, config);
                return QtConcurrent::run(&pool, [card, job] { return card.read(job->errorLimit); });
            } catch (const std::exception& e) {
                const auto reason = QString::fromUtf8(e.what());
                job->tree.error("card", job->name, reason, job->errorLimit);
                return QtFuture::makeReadyValueFuture(QJsonObject{{"error", reason}});
            }
        }).unwrap().then(this, [this, job](const QJsonObject& card) { return job->result(mutation(), card); });
}
}
