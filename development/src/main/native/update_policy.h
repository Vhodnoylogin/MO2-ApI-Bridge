#pragma once
#include <QJsonArray>
#include <QJsonObject>
#include <QSet>

namespace bridge::updates {
// File identity is scoped to one Nexus game and mod. Version labels are opaque.
struct Downloads {
    QSet<qint64> ids;
    QSet<QString> names;
};

QString stamp(qint64 seconds);
qint64 uploadTime(const QString& name);
QJsonObject decide(const QJsonArray& files, const Downloads& downloaded, qint64 installed, int limit, qint64 disk);
}
