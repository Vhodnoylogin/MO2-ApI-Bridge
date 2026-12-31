#pragma once
#include "update_inputs.h"
#include <QDeadlineTimer>
#include <QFuture>
#include <QPointer>
#include <QTimer>
#include <functional>

class QNetworkAccessManager;

namespace bridge::updates {
struct Reply {
    int status = 0;
    QJsonObject quota;
    QByteArray body;
    QString error;
    bool stop = false;
};
using Request = std::function<QFuture<Reply>(const Page&, int)>;

// Only one request can be admitted at a time per server boot. Synchronous
// inventory and event-driven delivery stay on the MO2 thread. Workers receive
// only copied data. The private Request seam is used by offline test fixtures.
class Service final : public QObject {
    struct Sweep;
    using Work = std::shared_ptr<Sweep>;
    Catalog messages;
    QJsonObject settings, quota;
    QTimer timer;
    QDeadlineTimer nextRequest;
    QNetworkAccessManager* network = nullptr;
    Request transport;
    QList<Work> queue;
    int delay, reserve, fails = 0, stopAfter, newer;
    qint64 remaining = -1;
    QString via, suspended;
    bool processing = false;
    QFuture<Reply> send(const Page& page, int timeoutMs);
    void schedule();
    void advance();
    void consume(const Work& job, const Page& page, const Reply& reply);
    void append(const Work& job, QJsonObject row);
    void finish(const Work& job, const QString& stop = {});
    void failed(const Work& job);
public:
    explicit Service(const QJsonObject& updates, Catalog catalog, Request substitute = {});
    QFuture<QJsonObject> run(Snapshot snapshot);
};
}
