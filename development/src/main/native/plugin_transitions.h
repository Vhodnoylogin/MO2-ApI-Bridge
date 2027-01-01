#pragma once
#include "plugin_graph.h"
#include "catalog.h"
#include <optional>

namespace bridge::order {
// Keys use Unicode case folding only for graph edges. Public requests and
// receipts keep the spelling that MO2 accepts, including non-ASCII paths.
using Active = QSet<QString>;
struct Dependencies {
    QStringList keys;
    QHash<QString, QString> names;
    Links required, users;
    QJsonObject states;
    bool complete = true;
    explicit Dependencies(const QJsonArray& rows);
    Active active(const QJsonObject& overrides = {}) const;
    QJsonArray conflicts(const Active& before, const Active& after) const;
    std::optional<QJsonArray> ordered(const QJsonArray& changes) const;
    QStringList cascade(const QJsonObject& wanted, const Active& memory, const Active& disk) const;
};

struct Projection {
    QJsonObject result, wanted, before;
    Active memory, disk;
    bool approved = false;
    Projection(const Dependencies& graph, const QJsonObject& args, const Catalog& messages,
               const QJsonValue& saved, const QString& digest, const QString& profile, const QString& folder);
private:
    void planStates(const Dependencies& graph, const QJsonObject& args, const Catalog& messages,
                    const QJsonValue& saved, const QString& digest, const QString& profile, const QString& folder);
};
QJsonObject pluginStates(const QJsonObject& body, const Catalog& messages);
QJsonObject keyed(const QJsonObject& values);
Active project(Active active, const QJsonObject& changes);
QJsonArray stateDelta(const QJsonObject& wanted, const QJsonObject& before);
}
