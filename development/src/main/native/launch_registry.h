#pragma once
#include "change.h"
#include "process_tree.h"
#include <QDeadlineTimer>
#include <QObject>
#include <QTimer>

namespace bridge::process {
struct Target {
    QString game, loader;
    Family images;
    Target(QString binary, const QString& directory);
    QString role(const QString& image) const;
};

// All process evidence is bound to handles returned by the organizer or
// opened and verified while tracing descendants. No later PID-only lookup.
class Launch final {
    const Target target;
    const QJsonObject metadata;
    const int limit;
    const QDeadlineTimer deadline;
    mutable QMutex lock;
    QList<Reference> children;
    bool sampling = false;
public:
    const Reference root;
    Launch(Target expected, Reference pin, const QString& key, const QString& binary,
           const QString& record, const QJsonObject& body, int maximum, int durationMs);
    bool watching() const;
    void refresh();
    QJsonObject snapshot() const;
    QJsonObject reply(const QJsonObject& request, bool waited) const;
};

class Registry final : public QObject {
    using Entry = std::shared_ptr<Launch>;
    QMap<QString, Entry> entries;
    QTimer observer;
    int limit, duration;
    QFuture<void> observing;
    void poll();
public:
    Registry(const QJsonObject& settings, QObject* parent);
    QFuture<QJsonObject> retain(const Change& change, const QJsonObject& request, Target target, Reference root);
    QFuture<QJsonObject> read(const QString& boot, const QStringList& pending, const QJsonValue& busy) const;
    Reference find(const QString& key) const;
    bool owns(quint32 pid, const QJsonObject& body) const;
};
}
