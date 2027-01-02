#include "operations.h"
#include "json_wire.h"
#include <QTimer>
#include <QUuid>
#include <chrono>

namespace bridge {
QString identifier() { return QUuid::createUuid().toString(QUuid::Id128); }

QFuture<http::Reply> ready(http::Reply reply) {
    return QtFuture::makeReadyValueFuture(std::move(reply));
}

MutationGate::Hold MutationGate::acquire(const QString& op, const QString& boot, std::optional<qint64> expected) {
    QMutexLocker guard(&lock);
    if (!owner.expired() || (expected && *expected != generation)) return {};
    auto lease = std::make_shared<Lease>(op, boot);
    owner = lease;
    ++generation;
    return lease;
}

QJsonObject MutationGate::observation() const {
    QMutexLocker guard(&lock);
    return {{"generation", generation}, {"active", !owner.expired()}};
}

QJsonValue MutationGate::current() const {
    QMutexLocker guard(&lock);
    if (const auto lease = owner.lock())
        return QJsonObject{{"op", lease->operation}, {"serverBootId", lease->boot}};
    return QJsonValue::Null;
}

std::optional<qint64> MutationGate::readable(const QString& samplingBoot) const {
    QMutexLocker guard(&lock);
    const auto lease = owner.lock();
    if (lease && !(((lease->operation == "run" && lease->waitingForProcess) || lease->operation == "environmentFinish") &&
                   !samplingBoot.isEmpty() && samplingBoot == lease->boot)) return {};
    return generation;
}

bool MutationGate::active(const Hold& lease, const QString& boot) const {
    QMutexLocker guard(&lock);
    return lease && lease->boot == boot && lease == owner.lock();
}

void Response::finish(http::Reply reply) {
    if (!responded.exchange(true)) {
        promise.addResult(std::move(reply));
        promise.finish();
    }
}

namespace {
QJsonValue field(const QJsonObject& args, const QString& name) {
    return args.contains(name) ? args.value(name) : QJsonValue::Null;
}
}

Operation::Operation(const QString& bootId, const http::Request& r, int maxStages)
    : route(r.path), caller(field(r.args, "callerRunId")), external(field(r.args, "operationId")),
      limit(qMax(1, maxStages)), boot(bootId), id(boot + ":" + identifier()) {
    append("accepted");
}

void Operation::append(const QString& stage, const QString& job) {
    using namespace std::chrono;
    QJsonObject event{{"stage", stage}, {"monotonicSec", duration<double>(steady_clock::now().time_since_epoch()).count()}};
    if (!job.isEmpty()) event.insert("jobId", job);
    if (stages.size() == limit) stages.removeFirst();
    stages.append(event);
}
void Operation::begin() {
    QMutexLocker guard(&lock);
    if (state == "accepted") append(state = "running");
}
void Operation::stage(const QString& stage, const QString& job) {
    QMutexLocker guard(&lock);
    append(stage, job);
}
void Operation::nativeStage(const QString& stage, const QJsonObject& job) {
    QMutexLocker guard(&lock);
    native = job;
    append(stage, job.value("id").toString());
}

void Operation::deferClose(qint64 expected, const QJsonObject& observed, const QString& phase) {
    QMutexLocker guard(&lock);
    deferred = {{"schema", "mo2-close-deferral/1"}, {"state", "deferred"}, {"reason", "downloadsChanged"},
        {"phase", phase}, {"closeAttempted", false}, {"operationId", external}, {"pid", observed.value("pid")},
        {"expectedDownloadSeq", expected}, {"observedDownloadSeq", observed.value("seq")},
        {"downloadState", observed.value("state")}};
    append("mo2CloseDeferredForDownloads");
}

void Operation::finish(http::Reply reply) {
    QMutexLocker guard(&lock);
    if (outcome) return;
    const auto result = reply.payload.toObject();
    if (result.value("failed").toBool()) reply.status = 500;
    state = reply.status >= 400 ? "failed" :
        result.value("applied") == QJsonValue(false) ? "refused" : "succeeded";
    append(state);
    outcome = std::move(reply);
}

bool Operation::terminal() const {
    QMutexLocker guard(&lock);
    return outcome.has_value();
}

QJsonObject Operation::snapshotLocked() const {
    QJsonObject out{{"id", id}, {"route", route}, {"state", state}, {"callerRunId", caller},
                    {"operationId", external}, {"terminal", outcome.has_value()}, {"stages", stages}};
    if (!deferred.isEmpty()) out.insert("mo2Close", deferred);
    if (!native.isEmpty()) out.insert("mainThreadJob", native);
    if (outcome) {
        out.insert("httpStatus", outcome->status);
        out.insert("result", outcome->payload);
    }
    return out;
}

void Operation::attachLaunch(std::function<QJsonObject()> observe) {
    QMutexLocker guard(&lock);
    if (route == "/run" && !launchEvidence) launchEvidence = std::move(observe);
}
QJsonObject Operation::snapshot() const {
    QMutexLocker guard(&lock);
    auto status = snapshotLocked();
    status.insert("serverBootId", boot);
    const auto reread = launchEvidence;
    guard.unlock();
    if (reread) {
        const auto observation = reread();
        if (!observation.isEmpty()) status.insert("launch", observation);
    }
    return status;
}

http::Reply Operation::reply() const {
    QMutexLocker guard(&lock);
    if (outcome && !outcome->payload.isObject()) return *outcome;
    QJsonObject result = outcome ? outcome->payload.toObject() : QJsonObject{{"pending", true}};
    result.insert("operation", snapshotLocked());
    result.insert("serverBootId", boot);
    return {outcome ? outcome->status : 202, result};
}

Operations::Operations(QString bootId, Catalog catalog, int maxRecords, int wait, int stages)
    : messages(std::move(catalog)), limit(maxRecords), waitMs(wait), stageLimit(stages), boot(std::move(bootId)) {}

QFuture<http::Reply> Operations::invoke(const http::Request& request, const Action& action) {
    const auto bad = [](const QString& message) { return ready(http::Reply::error(400, message, "badRequest")); };
    const auto& body = request.args;
    for (const auto* name : {"idempotencyKey", "operationId", "callerRunId", "expectedServerBootId"}) {
        const auto value = field(body, name);
        if (!value.isNull() && (!value.isString() || value.toString().isEmpty() || value.toString().toUcs4().size() > 200))
            return bad(messages("err.operationField", {{"field", name}}));
    }
    const auto expected = field(body, "expectedServerBootId");
    if (!expected.isNull() && expected != boot) return bad(messages("err.bootMismatch"));
    QList<decltype(aliases)::key_type> keys;
    for (const auto* name : {"idempotencyKey", "operationId"}) {
        const auto key = body.value(name).toString();
        if (!key.isEmpty()) keys.append({request.path, name, key});
    }
    if (!keys.isEmpty() && expected.isNull()) return bad(messages("err.expectedBoot"));
    const auto digest = keys.isEmpty() ? QString{} : fingerprint(body, request.rawBody);
    Record record;
    {
        QMutexLocker guard(&lock);
        for (const auto& key : std::as_const(keys)) {
            const auto it = aliases.constFind(key);
            if (it == aliases.cend()) continue;
            if (it->digest != digest || (record && it->record != record)) return bad(messages("err.operationConflict"));
            record = it->record;
        }
        if (record) return ready(record->reply());
        if (stopped || records.size() >= limit)
            return ready(http::Reply::error(500, messages("err.operationCapacity"), "bridgeFailure"));
        record = std::make_shared<Operation>(boot, request, stageLimit);
        records.insert(record->id, record);
        for (const auto& key : std::as_const(keys)) aliases.insert(key, {record, digest});
    }
    auto response = std::make_shared<Response>();
    auto future = response->future();
    const auto deliver = [record, response](http::Reply reply) {
        record->finish(std::move(reply));
        response->finish(record->reply());
    };
    // Keep only weak references in the wait timer. Completed reports (including
    // large results) must not be retained by the listener after a restart.
    // A cold deployment audit can take longer than a client's HTTP deadline.
    const auto responseMs = request.path.startsWith("/environment/") ? qMin(waitMs, 500) : waitMs;
    QTimer::singleShot(responseMs, [weak = std::weak_ptr(response), rec = std::weak_ptr(record)] {
        if (auto out = weak.lock(); out && !out->finished())
            if (auto value = rec.lock()) out->finish(value->reply());
    });
    record->begin();
    try {
        action(record).then(QtFuture::Launch::Sync, deliver)
            .onFailed([deliver] { deliver(http::Reply::error(500, "Bridge operation failed", "bridgeFailure")); })
            .onCanceled([deliver] { deliver(http::Reply::error(500, "Bridge operation cancelled", "bridgeFailure")); });
    } catch (const std::invalid_argument& error) {
        deliver(http::Reply::error(400, QString::fromUtf8(error.what()), "badRequest"));
    } catch (...) {
        deliver(http::Reply::error(500, "Bridge operation failed", "bridgeFailure"));
    }
    return future;
}

http::Reply Operations::status(const QString& id) const {
    QMutexLocker guard(&lock);
    const auto record = records.value(id);
    if (!record) return http::Reply::error(400, messages("err.noOperation", {{"id", id}}), "badRequest");
    guard.unlock();
    return {200, record->snapshot()};
}

// Reconcile a lost initial response using the original admission index.
// A miss can race an in-flight request and never authorizes a second POST.
http::Reply Operations::lookup(const QString& route, const QString& operationId) const {
    QMutexLocker guard(&lock);
    const auto record = aliases.value({route, "operationId", operationId}).record;
    guard.unlock();
    if (!record)
        return {404, QJsonObject{{"code", "operationNotObserved"}, {"serverBootId", boot},
                                {"route", route}, {"operationId", operationId}}};
    return {200, record->snapshot()};
}

OutcomeTable Operations::retire() {
    QMutexLocker guard(&lock);
    stopped = true;
    OutcomeTable retained;
    for (const auto& record : std::as_const(records))
        if (record->boot != boot || !record->terminal()) retained.insert(record->id, record);
    return retained;
}
void Operations::retain(const OutcomeTable& earlier) {
    QMutexLocker guard(&lock);
    records.insert(earlier);
}
bool Operations::draining() const {
    QMutexLocker guard(&lock);
    for (const auto& record : records)
        if (record->boot != boot && !record->terminal()) return true;
    return false;
}
}
