#pragma once
#include <QJsonArray>
#include <optional>

namespace bridge::updates {
std::optional<QJsonArray> parseFiles(const QByteArray& payload);
}
