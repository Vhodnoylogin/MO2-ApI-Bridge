#pragma once
#include <QJsonValue>

namespace bridge {
// Python-compatible sorted JSON for idempotency keys and persisted receipts.
// Pass the original validated JSON to preserve the 1 versus 1.0 distinction.
// The same hints let strict integer fields reject JSON floats that Qt rounds
// to integer storage, including 1.0 and 1e0. Only use after parsing valid JSON.
QJsonValue numberHints(QByteArrayView source);
bool floatToken(const QJsonValue& value, const QJsonValue& hint);
QByteArray compactJson(const QJsonValue& value, QByteArrayView source = {});
QString fingerprint(const QJsonValue& value, QByteArrayView source = {});
}
