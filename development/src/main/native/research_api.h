#pragma once
#include "http_server.h"
#include "research_job.h"
#include <QMutex>
#include <QPointer>

namespace bridge {

struct ResearchBoundary {
    QString profile;
    QJsonObject roots;
    qint64 generation = 0, profileCursor = 0;
    bool operator==(const ResearchBoundary&) const = default;
};

struct ResearchPackage {
    QString executable, manifest, version, reason;
    QByteArray digest;
    static ResearchPackage discover(const QString& folder, const QString& version);
    QJsonObject capabilities() const;
};

class ResearchApi final : public QObject {
public:
    using Sample = std::function<ResearchBoundary(const QJsonObject&)>;
    ResearchApi(QString instanceId, QString serverBootId, QString directory, QString version,
                Catalog catalog, Sample sample, ResearchJob::Read read, QObject* parent);
    ~ResearchApi() override;
    // These three methods are also available from the I/O thread.
    QJsonObject capabilities() const;
    bool running() const;
    QJsonObject status(const QJsonObject& query = {}) const;
    // Run on the organizer thread only. The analysis runs in the child.
    QJsonObject start(const QJsonObject& body);
    QJsonObject cancel(const QJsonObject& body);
    void close();
    void setClosing(bool value) { closing = value; }
private:
    const QString instance, boot, directory, version;
    const Catalog catalog;
    const Sample sample;
    const ResearchJob::Read read;
    bool stopping = false, closing = false;
    mutable QMutex lock;
    QList<QJsonObject> history;
    ResearchPackage package;
    QPointer<ResearchJob> current;
    QJsonObject& find(const QJsonValue& id);
    void finish(const QString& id, const ResearchBoundary& original, const QString& mode,
                const QJsonObject& report, QString error);
};

// The menu and HTTP API use the same matching rules and source row indexes.
QString crcLabel(const QJsonValue& number);
QJsonArray findingModels(const QJsonObject& finding, const QJsonObject& profile);
QJsonArray matching(const QJsonArray& rows, const QString& level, const QString& text,
                    const QJsonObject& profile = {}, QHash<qsizetype, QString>* cache = nullptr);
QJsonObject selectReport(QJsonObject job, const QJsonObject& args);
void validateResearch(const QJsonObject& body, const Catalog& catalog);
QStringList requestedPaths(const QJsonArray& paths, const Catalog& catalog, int limit = 256);
}
