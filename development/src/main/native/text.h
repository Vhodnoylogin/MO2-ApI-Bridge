#pragma once
#include <QString>
#include <QCryptographicHash>
#include <optional>

namespace research {
QString folded(const QString& name);
std::optional<QString> utf8(QByteArrayView raw, bool removeBom = true);
inline QString sha256(QByteArrayView bytes) {
    return QString::fromLatin1(QCryptographicHash::hash(bytes, QCryptographicHash::Sha256).toHex());
}
}
