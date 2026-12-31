#pragma once
#include <QJsonObject>
#include <QMap>
#include <QSet>
#include <memory>

namespace bridge::process {
struct Edge { quint32 parent; QString name; };
using Table = QMap<quint32, Edge>;
bool snapshot(Table& result);
struct Identity {
    quint32 pid = 0;
    qint64 born = 0, exited = 0;
    QString path;
    bool same(const Identity& other) const;
    bool known() const { return pid && born && !path.isEmpty(); }
    QJsonObject json() const;
};
struct Reference {
    // Pin process objects, including a completed loader. Never infer process
    // ownership from a filename, a PID or a disappearing window alone.
    std::shared_ptr<void> handle;
    Identity identity;
    quint32 parent = 0;
    QString role;
    static Reference accept(void* handle);
    Identity observe() const;
    QJsonValue alive() const;
    QJsonValue exitCode() const;
    QJsonValue card(bool linked) const;
    bool liveIdentity() const;
};
using ProcessMap = QMap<quint32, Reference>;
using Identities = QMap<quint32, Identity>;
using Family = QMap<QString, QString>; // image name -> required absolute path, if applicable
QSet<quint32> candidates(const Table& rows, const Identities& anchors, const Family& family);
QList<quint32> verify(const Table& rows, Identities anchors, const Identities& children);
QList<Reference> discover(const QList<Reference>& parents, const Family& family, int limit);
}
