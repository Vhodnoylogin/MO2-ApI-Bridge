#pragma once
#include <QFuture>
#include <QJsonObject>
#include <QThreadPool>
#include <functional>

namespace MOBase { class IOrganizer; }

namespace bridge {
class Catalog;
// MO2 calls are confined to the Qt thread. Verification samples the mapping
// twice, with a bounded hash pass on a separate thread between observations.
class OrganizerRead final : public QObject {
public:
    using Mutation = std::function<QJsonObject()>;
    OrganizerRead(MOBase::IOrganizer& organizer, QString instanceId, QString serverBootId,
                  Mutation mutation, QObject* parent);
    QJsonObject snapshot() const;
    QFuture<QJsonObject> query(const QString& path, const QJsonObject& args, const Catalog& messages,
                              const QJsonObject& config);
    QJsonObject lookup(const QJsonObject& body) const;
    QFuture<QJsonObject> verify(const QJsonObject& body, qint64 budget, int timeoutMs);
private:
    MOBase::IOrganizer& host;
    QString instance, boot;
    Mutation mutation;
    QThreadPool pool;
    QStringList paths(const QJsonObject& body) const;
    QJsonObject order() const;
    QJsonArray sample(const QStringList& paths) const;
};
}
