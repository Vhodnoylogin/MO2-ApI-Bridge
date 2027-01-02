#pragma once
#include <QJsonArray>
#include <QJsonObject>
#include <functional>

namespace research {
// Parent-owned callbacks over private pipes. The worker has no network client.
using Read = std::function<QJsonObject(const QString& route, const QJsonValue& body)>;
QJsonObject observe(const QJsonObject& saved, const QJsonObject& request, const Read& read);

namespace proof {
QString dataPath(const QJsonValue& value);
QString absolutePath(const QJsonValue& value);
QJsonObject normalize(const QJsonObject& pin);
QJsonObject verify(const QJsonArray& pins, const QJsonObject& target, const QString& profilePath,
                   const Read& read);
}
}
