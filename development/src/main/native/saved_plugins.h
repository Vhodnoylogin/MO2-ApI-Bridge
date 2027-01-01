#pragma once
#include <QJsonArray>
#include <QJsonObject>

namespace research {
// Input is the parsed documents object from mo2-bridge/saved/1.
QJsonArray savedPlugins(const QJsonObject& documents, const QString& game);
}
