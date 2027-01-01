#pragma once
#include <QFutureWatcher>
#include <QJsonObject>
#include <QJsonArray>
#include <QSet>
#include <QProcess>
#include <QTimer>
#include <functional>

namespace bridge {
// One child and one completion. All callbacks execute on the owner's Qt
// thread, and the child alone performs the potentially long disk analysis.
// Inputs (including roots and any previous result) come from the host.
// Never select an executable, digest, endpoint or previous report over HTTP.
class ResearchJob final : public QObject {
public:
    using Read = std::function<QFuture<QJsonObject>(const QString&, const QJsonValue&)>;
    using Finished = std::function<void(const QJsonObject& result, const QString& error)>;
    explicit ResearchJob(QObject* parent);
    ~ResearchJob() override;
    void start(const QString& executable, const QByteArray& digest, QJsonObject inputs,
               Read read, Finished finished, int timeoutMs);
    void cancel();
private:
    QProcess process;
    QTimer timer;
    QByteArray buffer, accessKey;
    int port = 0;
    QJsonObject result;
    QString error, schema;
    QJsonArray expectedProfiles, names, fragments;
    QSet<QString> received;
    qsizetype totalBytes = 0;
    bool compatibility = false;
    QFutureWatcher<QJsonObject> response;
    Read read;
    Finished finished;
    bool started = false, terminal = false, waiting = false;
    void receive();
    void handle(const QJsonObject& message);
    void send(const QJsonObject& message);
    void stop(const QString& reason);
    void finish();
};
}
