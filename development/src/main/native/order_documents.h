#pragma once
#include "guarded_file.h"
#include "order_evidence.h"

namespace bridge::order {
struct Document {
    QString path;
    research::FileStamp identity;
    QByteArray raw;
    QString sha;
    explicit Document(const QString& path);
    bool current() const;
    void replaceable() const;
    QJsonObject recovery(bool markersOnly) const;
    QJsonObject publish(const QByteArray& next, const QStringList& changes, const QJsonObject& saved) const;
};
}
