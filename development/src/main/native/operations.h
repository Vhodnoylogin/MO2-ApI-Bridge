#pragma once
#include "http_server.h"
#include <QJsonArray>
#include <QMutex>
#include <QPromise>
#include <atomic>
#include <memory>
#include <optional>

namespace bridge {

class MutationGate {
public:
    struct Lease {
        const QString operation, boot;
        std::atomic_bool waitingForProcess = false;
        Lease(QString operation, QString boot) : operation(std::move(operation)), boot(std::move(boot)) {}
    };
    using Hold = std::shared_ptr<Lease>;
    Hold acquire(const QString& operation, const QString& boot, std::optional<qint64> expected = {});
    QJsonObject observation() const;
    QJsonValue current() const;
    std::optional<qint64> readable(const QString& samplingBoot = {}) const;
    bool active(const Hold& lease, const QString& boot) const;
private:
    mutable QMutex lock;
    std::weak_ptr<Lease> owner;
    qint64 generation = 0;
};

// Complete once, independently of the lifetime of the requesting socket.
class Response final {
    QPromise<http::Reply> promise;
    std::atomic_bool responded = false;
public:
    Response() { promise.start(); }
    QFuture<http::Reply> future() const { return promise.future(); }
    bool finished() const { return responded.load(); }
    void finish(http::Reply reply);
};

class Operation final {
    const QString route;
    const QJsonValue caller, external;
    const int limit;
    mutable QMutex lock;
    QString state = "accepted";
    QJsonArray stages;
    QJsonObject deferred, native;
    std::function<QJsonObject()> launchEvidence;
    std::optional<http::Reply> outcome;
    QJsonObject snapshotLocked() const;
    void append(const QString& state, const QString& job = {});
public:
    const QString boot, id;
    Operation(const QString& boot, const http::Request& request, int limit);
    void begin();
    void stage(const QString& state, const QString& job = {});
    void attachLaunch(std::function<QJsonObject()> observe);
    void nativeStage(const QString& state, const QJsonObject& job);
    void deferClose(qint64 expected, const QJsonObject& observed, const QString& phase);
    void finish(http::Reply reply);
    bool terminal() const;
    QJsonObject snapshot() const;
    http::Reply reply() const;
};
using Record = std::shared_ptr<Operation>;
using Action = std::function<QFuture<http::Reply>(const Record&)>;
using OutcomeTable = QMap<QString, Record>;

class Operations final {
    struct Alias {
        Record record;
        QString digest;
    };
    const Catalog messages;
    const int limit, waitMs, stageLimit;
    mutable QMutex lock;
    OutcomeTable records;
    QMap<std::tuple<QString, QString, QString>, Alias> aliases;
    bool stopped = false;
public:
    const QString boot;
    Operations(QString boot, Catalog messages, int limit = 4096, int waitMs = 120000, int stageLimit = 16);
    QFuture<http::Reply> invoke(const http::Request& request, const Action& action);
    http::Reply status(const QString& id) const;
    http::Reply lookup(const QString& route, const QString& operationId) const;
    OutcomeTable retire();
    void retain(const OutcomeTable& earlier);
    bool draining() const;
};
QString identifier();
QFuture<http::Reply> ready(http::Reply reply);
}
