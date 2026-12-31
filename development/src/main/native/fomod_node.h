#pragma once
#include "fomod.h"

namespace bridge::fomod {
struct Node {
    QString tag, text, tail;
    QList<QPair<QString,QString>> attributes;
    QList<Node> children;
    QString get(const QString& key, const QString& fallback = {}) const;
    const Node* find(const QString& query) const;
    QList<const Node*> all(const QString& query) const;
    QJsonValue attribute(const QString& key) const;
    QJsonValue content(const QString& key) const;
};
QJsonValue rules(const Node* node);
QJsonArray expand(const QList<const Node*>& entries, const Members& members, const QString& prefix);
}
