#pragma once
#include <QJsonArray>
#include <QJsonObject>
#include <QSet>

namespace bridge {
using Links = QHash<QString, QStringList>;
QSet<QString> dependents(QSet<QString> roots, const Links& edges);
QJsonObject changes(const QJsonObject& samples);
QJsonObject graph(const QString& profile, const QJsonArray& plugins, const QJsonObject& query,
                  const QJsonArray& providers = {}, bool diagnoses = false);
QJsonObject affectedPlugins(const QJsonArray& plugins, const QSet<QString>& mods, QJsonArray providers);
bool unicodeLess(const QString& a, const QString& b);
}
