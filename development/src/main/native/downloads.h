#pragma once
#include <QJsonObject>

namespace research {
class PinnedInputs;
QJsonObject installedMetadata(PinnedInputs&, const QString& path);
QJsonObject downloadsReport(const QJsonObject& saved, const QJsonObject& request);
}
