#pragma once
#include "main_jobs.h"
#include "change.h"
#include "research_api.h"

namespace bridge {
QString one(const QJsonObject& query, const QString& key, const QString& fallback = {});
QJsonObject parameters(const QJsonObject& query);
class Events {
    mutable QMutex lock;
    qint64 cursor = 0, profile = 0;
    QJsonArray records;
    QJsonObject hooks;
public:
    void hook(const QString& name, bool active);
    void add(const QString& type, const QStringList& names = {}, const QJsonObject& downloads = {});
    qint64 profileCursor() const;
    QJsonObject read(const QString& boot, const QJsonObject& query) const;
};

struct SessionOptions {
    QString boot, instance, profiles, version, build, directory, docs, runtime;
    Catalog messages;
    int pathLimit = 256, pingMs = 15000, uiMs = 120000;
    int maxJobs = 4096, maxOperations = 4096, waitMs = 120000, maxStages = 16;
    QJsonObject capabilities;
};

// Host callbacks execute on the Qt thread except for download snapshots,
// which are copied under the monitor's own lock.
struct Host {
    // Optional read adapters. Full access is the default for new routes.
    QMap<QString, http::Access> queries, fresh;
    QMap<QString, QString> changes;
    std::function<QFuture<QJsonObject>(const Change&)> write;
    std::function<QJsonObject(const QJsonObject&)> windowAction;
    std::function<QString()> profile;
    std::function<QJsonObject(const QString& mode)> roots;
    std::function<QJsonObject()> ping, activity;
    std::function<void()> refreshDownloads, closeWindow;
    std::function<bool()> canClose;
    std::function<bool(const QString& lease, const QString& profile, const QString& record)> activeLaunch;
    std::function<QFuture<QJsonObject>(const QString&, const QJsonObject&)> read;
};

class Session final : public QObject {
    const SessionOptions options;
    const Host host;
    MutationGate& mutations;
    Events& events;
    MainJobs jobs;
    Operations operations;
    ResearchApi api;
    http::Server server;
    QJsonArray researchRoutes;
    bool researchEnabled = false, observerEnabled = false;
    bool stopping = false;
    MutationGate::Hold closeLease;
    void expected(const QJsonObject& body, const QString& profile) const;
    bool permitted(const QJsonObject& body, const Record& record, const QString& phase);
    http::Reply closeWindow(const QJsonObject& body, const Record& record);
    void releaseClose();
    QJsonObject session(const QJsonObject& ping = {}) const;
    QFuture<http::Reply> launchStatus(const QJsonObject& args);
    QJsonObject history(const QJsonObject& query) const;
    ResearchBoundary boundary(const QJsonObject& body) const;
    QFuture<QJsonObject> nativeRead(QString path, QJsonObject args);
    QFuture<QJsonObject> privateRead(const QString& route, const QJsonValue& body);
    QFuture<http::Reply> change(const http::Request& request, const Record& record);
    QFuture<http::Reply> dispatch(const http::Request& request);
public:
    Session(SessionOptions options, Host host, MutationGate& mutations, Events& events, QObject* parent);
    ~Session() override;
    quint16 start(http::Settings settings, quint16 firstPort, int attempts = 1);
    void stop();
    ResearchApi& researchApi() { return api; }
    Operations& log() { return operations; }
};
}
