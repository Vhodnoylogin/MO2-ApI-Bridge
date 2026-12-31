#pragma once
#include <QByteArrayView>
#include <QJsonObject>

namespace bridge::image {
constexpr qint64 MaxBytes = 32 * 1024 * 1024;
// Inspect static headers and direct import names only. Never map executable code.
QJsonObject headers(QByteArrayView bytes, bool dll = true);
}
