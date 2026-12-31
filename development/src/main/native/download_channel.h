#pragma once
#include <QJsonObject>
#include <memory>

namespace bridge {
// Named objects are scoped to a Windows session and one process lifetime.
// A valid idle frame is a hint to recheck, never permission to close MO2.
class DownloadChannel {
public:
    DownloadChannel(QString instanceId, QString bootId);
    ~DownloadChannel();
    DownloadChannel(const DownloadChannel&) = delete;
    DownloadChannel& operator=(const DownloadChannel&) = delete;
    bool publish(QJsonObject row);
    QJsonObject identify(QJsonObject row) const;
    qint64 birth() const;
    static qint64 now();
private:
    struct Impl;
    std::unique_ptr<Impl> impl;
};
}
