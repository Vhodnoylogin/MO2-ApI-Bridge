#pragma once
#include <QJsonObject>
#include <QJsonArray>
namespace MOBase { class IOrganizer; }
namespace bridge::order {
struct Sample {
    QStringList names;
    QJsonObject states, priorities, indexes;
    QJsonObject memory(bool withIndexes = false) const;
};
Sample capture(MOBase::IOrganizer& org, bool withIndexes = false);
QString pathKey(const QString& path);
QJsonObject fileEvidence(const QString& path, QByteArrayView bytes);
QStringList orderLines(const QByteArray& raw, bool system);
QJsonObject check(const QStringList& order, const QJsonObject& states, const QStringList& primary,
                  const QStringList& diskOrder, const QStringList& plugins);
QJsonObject durable(const QString& root, const Sample& sample, const QStringList& primary);
QJsonObject preservation(MOBase::IOrganizer& org);
QJsonObject differences(const QJsonObject& before, const QJsonObject& after);
}
