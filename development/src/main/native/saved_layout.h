#pragma once
#include <QJsonObject>

namespace research {
QJsonObject savedLayout(const QString& instance);
void verifyRoots(const QJsonObject& paths, const QJsonObject& expected);
}
