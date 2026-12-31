#pragma once
#include <QString>
#include <optional>

namespace research {
QString folded(const QString& name);
std::optional<QString> utf8(QByteArrayView raw, bool removeBom = true);
QString sha256(QByteArrayView bytes);
}
