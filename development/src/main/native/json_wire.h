#pragma once
#include <QJsonValue>

namespace bridge {
// Python-compatible sorted JSON for idempotency keys and persisted receipts.
// Pass the original validated JSON to preserve the 1 versus 1.0 distinction.
QByteArray compactJson(const QJsonValue& value, QByteArrayView source = {});
QString fingerprint(const QJsonValue& value, QByteArrayView source = {});
}
