#pragma once
#include <QJsonObject>

namespace research {
QJsonObject exportSaved(const QString& instance, const QJsonObject& expectedRoots,
                        const QString& profile = {});
void recheckSaved(const QJsonObject& saved);
}
