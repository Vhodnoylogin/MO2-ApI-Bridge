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
    QJsonObject sortReceipt;
    bool sampling = false;
    bool sealed = false;
public:
    const Reference root;
    Launch(Target expected, Reference pin, const QString& key, const QString& binary,
           const QString& record, const QJsonObject& body, int maximum, int durationMs);
    bool records(const QString& id) const { return metadata.value("operationRecordId") == id; }
    bool watching() const;
    void refresh();
    QJsonObject snapshot() const;
    QJsonValue active() const;
    qint64 confirmedExit(bool seal = false);
    Identity exitedGame() const;
    void recordSort(const QJsonObject& receipt);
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
    QFuture<QJsonObject> retain(const Change& change, const QJsonObject& request, Target target, Reference root,
                                const std::function<void(const Entry&)>& retained = {});
    QFuture<QJsonObject> read(const QString& boot, const QStringList& pending, const QJsonValue& busy) const;
    QJsonValue active() const;
    Reference find(const QString& key) const;
    bool owns(quint32 pid, const QJsonObject& body) const;
};
}
