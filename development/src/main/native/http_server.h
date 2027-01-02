#pragma once
#include "catalog.h"
#include <QFuture>
#include <QJsonObject>
#include <QThread>
#include <functional>

namespace bridge::http {
struct Limits {
    int headerMs = 15000, bodyMs = 30000;
    int maxBodyBytes = 8388608, maxHandlers = 16;
    static Limits from(const QJsonObject& http);
};

enum class Access { Full, Research, Observer };
struct Request {
    QString path;
    // Query parameters are arrays of decoded strings, even if supplied once.
    QJsonObject args;
    bool post = false;
    Access access = Access::Full;
    QByteArray rawBody;
};

struct Reply {
    int status;
    QJsonValue payload;
    static Reply error(int status, const QString& message, const QString& code = {});
};

using Dispatch = std::function<QFuture<Reply>(const Request&)>;
struct Settings {
    Limits limits;
    Catalog messages;
    QByteArray token, researchToken, observerToken;
    QMap<QString, Access> get, post;
    Dispatch dispatch;
};

class Server final {
    QThread thread;
    QObject* context = nullptr;
    quint16 bound = 0;
public:
    Server() = default;
    ~Server();
    Q_DISABLE_COPY_MOVE(Server)
    // Dispatch runs on the private I/O thread. It must return a future without
    // blocking on MO2. Stop drains no pending Qt jobs and never waits for the UI.
    quint16 start(Settings settings, quint16 firstPort = 0, int attempts = 1);
    quint16 port() const { return bound; }
    void stop();
};
}
