#pragma once
#include "binary.h"
#include <QHash>
#include <QSet>

namespace research::compat {
struct Interface {
    QString name, parent, version;
    QHash<QString, QString> properties;
    QSet<QString> functions;
    QSet<std::pair<QString, QString>> calls;
};

Interface decodePex(Bytes data);
QString pexLayout(Bytes data, const QString& expectedName);
}
