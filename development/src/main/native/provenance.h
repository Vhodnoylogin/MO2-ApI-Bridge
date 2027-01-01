#pragma once
#include <QJsonObject>
#include <QVariant>

namespace bridge::metadata {
struct Files {
    QJsonValue rows = QJsonValue::Null;
    QString error;
};
Files installed(const QString& root, int limit);
qint64 id(const QJsonValue& value, bool allowZero = false);
QJsonObject assess(const QJsonValue& record, const QJsonObject& target, const Files& installed, int limit,
                   const QJsonObject& hints = {});
QJsonObject attach(QJsonObject card, const QVariant& raw, bool available, const QJsonObject& target, int limit);
}
