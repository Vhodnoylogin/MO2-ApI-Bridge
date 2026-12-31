#pragma once
#include <QJsonObject>
#include <optional>

namespace research {
// A document can be missing or partial even though its file was read correctly.
QJsonObject savedDocument(const QString& name, const std::optional<QByteArray>& raw);
}
