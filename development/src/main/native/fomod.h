#pragma once
#include "catalog.h"
#include <QJsonArray>
#include <QJsonObject>
#include <QMap>
#include <memory>

namespace bridge::fomod {
constexpr qsizetype ConfigLimit = 2'000'000;
using Members = QMap<QString,QString>;
struct Node;
struct Document {
    QString path;
    QMap<QString,QString> references;
    std::shared_ptr<const Node> root;
};
Document parse(const QString& path, const QByteArray& bytes);
QJsonObject evaluate(const QList<Document>& configs, const Members& members, const QJsonObject& states,
                     const QString& route, const QJsonObject& request, const QString& profile, const Catalog& messages);
}
