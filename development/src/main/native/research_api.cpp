#include "research_api.h"
#include "local_input.h"
#include "operations.h"
#include "text.h"
#include <QDir>
#include <QJsonDocument>

namespace bridge {
namespace {
constexpr int History = 3, Timeout = 120, CompatibilityTimeout = 1800;
const QString Worker = "research_worker.exe";

[[noreturn]] void bad(const QString& message) { throw std::invalid_argument(message.toStdString()); }

int locate(const QList<QJsonObject>& history, const QJsonValue& id) {
    for (int i = 0; i < history.size(); ++i) if (history.at(i).value("id") == id) return i;
    bad("Unknown or expired Research id");
}
}

ResearchPackage ResearchPackage::discover(const QString& folder, const QString& expected) {
    ResearchPackage out;
    out.version = expected;
    const auto refuse = [&](const char* reason) { out.reason = reason; return out; };
    try {
        QDir directory(folder);
        if (folder.isEmpty() || !directory.isAbsolute()) return refuse("notInstalled");
        const research::LocalFolder root(research::localPath(folder));
        if (!root.exists()) return refuse("notInstalled");
        const auto data = research::readRequired(research::childPath(root.path(), "manifest.json"), 65536);
        const auto info = QJsonDocument::fromJson(data).object();
        if (info.value("extension") != "research" || info.value("protocolVersion") != 2 ||
            info.value("version") != expected || info.value("target") != "windows-x64" ||
            info.value("worker") != Worker || info.contains("python") || info.contains("requiresPython"))
            return refuse("incompatible");
        const auto hash = info.value("sha256").toObject().value(Worker).toString().toLatin1();
        if (hash.size() != 64 || QByteArray::fromHex(hash).toHex() != hash) return refuse("invalidManifest");
        const auto file = root.stamp(Worker);
        if (!file.regular || file.size <= 0 || file.size > 64 * 1024 * 1024) return refuse("incomplete");
        out.executable = directory.absoluteFilePath(Worker);
        out.digest = hash;
        out.manifest = research::sha256(data);
    } catch (...) { return refuse("invalidManifest"); }
    return out;
}

QJsonObject ResearchPackage::capabilities() const {
    const bool ok = reason.isEmpty();
    return {{"installed", reason != "notInstalled"}, {"available", ok},
            {"reason", ok ? QJsonValue(QJsonValue::Null) : QJsonValue(reason)},
            {"requiresPython", QJsonValue::Null}, {"pythonVersion", QJsonValue::Null},
            {"version", ok ? QJsonValue(version) : QJsonValue(QJsonValue::Null)}, {"requiredVersion", version},
            {"manifestSha256", ok ? QJsonValue(manifest) : QJsonValue(QJsonValue::Null)},
            {"protocolVersion", 2}, {"modes", QJsonArray{"saved", "project", "observe", "generators", "compatibility", "downloads"}},
            {"findingFilters", QJsonArray{"level", "q"}}, {"pgDifferenceFilters", QJsonArray{"q"}},
            {"maxPaths", 256}, {"maxArchives", 256},
            {"timeoutSec", Timeout}, {"compatibilityTimeoutSec", CompatibilityTimeout},
            {"maxCompatibilityBytes", 64 << 20}, {"history", History}, {"maxMessageBytes", 16 << 20}};
}

ResearchApi::ResearchApi(QString instanceId, QString serverBootId, QString folder, QString expected,
                         Catalog messages, Sample boundary, ResearchJob::Read reader, QObject* parent)
    : QObject(parent), instance(std::move(instanceId)), boot(std::move(serverBootId)), directory(std::move(folder)),
      version(std::move(expected)), catalog(std::move(messages)), sample(std::move(boundary)), read(std::move(reader)),
      package(ResearchPackage::discover(directory, version)) {}

ResearchApi::~ResearchApi() {
    close();
    delete current.data();
}

bool ResearchApi::running() const {
    QMutexLocker guard(&lock);
    return !history.isEmpty() && !history.first().value("terminal").toBool();
}

QJsonObject ResearchApi::capabilities() const {
    QMutexLocker guard(&lock);
    return package.capabilities();
}

QJsonObject& ResearchApi::find(const QJsonValue& id) {
    return history[locate(history, id)];
}

QJsonObject ResearchApi::start(const QJsonObject& body) {
    Q_ASSERT(thread() == QThread::currentThread());
    validateResearch(body, catalog);
    const auto mode = body.value("mode").toString();
    const auto available = ResearchPackage::discover(directory, version);
    // A second caller must not replace the manifest pinned by a running job.
    if (closing || running()) bad("Research busy. Read /research/status before retrying.");
    {
        QMutexLocker guard(&lock);
        package = available;
    }
    if (!available.reason.isEmpty()) bad("Research unavailable: " + available.reason);
    const auto original = sample(body);
    const auto roots = original.roots;
    if ((mode == "project" || mode == "generators" || mode == "compatibility") && !roots.contains("game"))
        bad("MO2 game directory unavailable for physical analysis");
    auto request = body;
    for (const auto* key : {"expectedInstance", "expectedProfile", "expectedServerBootId"}) request.remove(key);
    if ((mode == "observe" || mode == "generators") && !request.contains("profile"))
        request.insert("profile", original.profile);
    if (mode == "observe" && request.value("profile") != original.profile)
        bad("Observation requires the active profile");
    if (stopping) bad("Bridge stopping");
    if (closing || running()) bad("Research busy. Read /research/status before retrying.");
    QJsonValue previous(QJsonValue::Null);
    QMutexLocker guard(&lock);
    if (request.contains("savedId")) {
        const auto& earlier = find(request.value("savedId"));
        if (earlier.value("mode") != "saved" || earlier.value("state") != "done") bad("Expected a completed saved job");
        if (earlier.value("manifestSha256") != package.manifest) bad("Research package changed. Start a new saved job.");
        previous = earlier.value("result");
    }
    const auto id = identifier();
    const int seconds = mode == "compatibility" ? CompatibilityTimeout : Timeout;
    const QJsonObject entry{{"id", id}, {"mode", mode},
        {"profile", request.contains("profile") ? request.value("profile") : QJsonValue(QJsonValue::Null)},
        {"timeoutSec", seconds}, {"serverBootId", boot}, {"instanceId", instance},
        {"manifestSha256", package.manifest}, {"activeProfile", original.profile}, {"state", "running"}, {"terminal", false}};
    const QJsonObject inputs{{"instance", roots.value("instance")}, {"roots", roots},
                             {"request", request}, {"previous", previous}};
    current = new ResearchJob(this);
    history.prepend(entry);
    if (history.size() > History) history.removeLast();
    guard.unlock();
    current->start(available.executable, available.digest, inputs, read,
        [this, id, original, mode](const QJsonObject& result, const QString& error) {
            finish(id, original, mode, result, error);
        }, seconds * 1000);
    return entry;
}

void ResearchApi::finish(const QString& id, const ResearchBoundary& original, const QString& mode,
                         const QJsonObject& report, QString error) {
    if (error.isEmpty() && !stopping) {
        try {
            if (sample({{"mode", mode}}) != original)
                error = "Profile, roots or Bridge state changed during Research";
            else if (ResearchPackage::discover(directory, version).manifest != package.manifest)
                error = "Research package changed during analysis";
        } catch (const std::exception& e) { error = QString::fromUtf8(e.what()); }
        catch (...) { error = "Failed Research boundary check"; }
    }
    QMutexLocker guard(&lock);
    auto& entry = find(id);
    if (current) current->deleteLater();
    current = nullptr;
    if (stopping || entry.value("state") == "cancelling" || error == "cancelled")
        entry.insert("state", "cancelled");
    else if (error == "timedOut") entry.insert("state", error);
    else if (!error.isEmpty()) {
        entry.insert("state", "failed");
        entry.insert("error", error.left(512));
    } else {
        entry.insert("state", "done");
        entry.insert("result", report);
        entry.insert("complete", report.value(mode == "compatibility" ? "readComplete" : "complete"));
    }
    entry.insert("terminal", true);
}

QJsonObject ResearchApi::status(const QJsonObject& query) const {
    static const QSet<QString> allowed{"id", "select", "offset", "limit", "level", "q"};
    QJsonObject args;
    for (auto i = query.begin(); i != query.end(); ++i) {
        if (!allowed.contains(i.key()) || (i.value().isArray() && i.value().toArray().size() != 1))
            bad("Unexpected or repeated Research parameter");
        args.insert(i.key(), i.value().isArray() ? i.value().toArray().first() : i.value());
    }
    QMutexLocker guard(&lock);
    if (history.isEmpty() && !args.contains("id")) return {{"state", "idle"}, {"terminal", true}};
    auto entry = history.at(args.contains("id") ? locate(history, args.take("id")) : 0);
    guard.unlock();
    return entry.contains("result") && !args.isEmpty() ? selectReport(entry, args) : entry;
}

QJsonObject ResearchApi::cancel(const QJsonObject& body) {
    Q_ASSERT(thread() == QThread::currentThread());
    if (body.size() != 1 || !body.contains("id")) bad("Expected a Research id");
    QMutexLocker guard(&lock);
    auto& entry = find(body.value("id"));
    const bool stop = entry.value("state") == "running";
    if (stop) entry.insert("state", "cancelling");
    auto reply = entry;
    reply.remove("result");
    guard.unlock();
    if (stop && current) current->cancel();
    return reply;
}

void ResearchApi::close() {
    stopping = true;
    if (current) current->cancel();
}
}
