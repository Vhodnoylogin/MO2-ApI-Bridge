#pragma once
#include "catalog.h"
#include <QJsonObject>

namespace bridge::input {
[[noreturn]] void invalid(const QString& reason);
QString repr(const QJsonValue& value);
bool flag(const QJsonObject& body, const QString& key, const Catalog& messages, bool fallback = false);
QString windowsArgument(const QString& value);
QJsonObject runRequest(const QJsonObject& body, const Catalog& messages, int waitSeconds);
}
