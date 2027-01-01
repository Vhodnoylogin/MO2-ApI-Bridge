#pragma once
#include <QJsonObject>

namespace research {
QString decodeSetting(QString value);
QJsonObject savedLayout(const QString& instance);
void verifyRoots(const QJsonObject& paths, const QJsonObject& expected);
}
