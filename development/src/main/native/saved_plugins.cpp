#include "saved_plugins.h"
#include "text.h"
#include <QHash>
#include <QSet>

namespace research {
QJsonArray savedPlugins(const QJsonObject& documents, const QString& game) {
    const bool se = game == "Skyrim Special Edition";
    const bool vr = game == "Skyrim VR";
    static const QSet<QString> masters{"skyrim.esm", "update.esm", "dawnguard.esm",
                                       "hearthfires.esm", "dragonborn.esm"};
    QSet<QString> creations;
    const QString prefix = "Creation Club: ";
    const auto mods = documents["modlist.txt"].toObject()["rows"].toArray();
    for (const auto& entry : mods) {
        const auto row = entry.toObject();
        const auto name = row["name"].toString();
        if (row["marker"] == "*" && name.startsWith(prefix))
            creations.insert(folded(name.mid(prefix.size())));
    }

    // Keep original spelling and insertion order, including rows found only in plugins.txt.
    QHash<QString, qsizetype> positions;
    QList<QJsonObject> rows;
    const auto plugins = documents["plugins.txt"].toObject();
    auto append = [&](const QJsonArray& entries, const QString& field, bool markers) {
        for (qsizetype i = 0; i < entries.size(); ++i) {
            const auto entry = entries.at(i).toObject();
            if (!entry.contains("name")) continue;
            const auto name = entry["name"].toString();
            const auto key = folded(name);
            const auto index = positions.value(key, rows.size());
            if (index == rows.size()) {
                positions.insert(key, index);
                rows.append(QJsonObject{{"plugin", name}, {"marker", QJsonValue::Null}});
            }
            rows[index].insert(field, i + 1);
            if (markers) rows[index].insert("marker", entry["marker"]);
        }
    };
    append(documents["loadorder.txt"].toObject()["rows"].toArray(), "loadOrderLine", false);
    append(plugins["rows"].toArray(), "pluginsLine", true);

    QJsonArray result;
    for (auto& row : rows) {
        const auto key = folded(row.value("plugin").toString());
        const auto marker = row.value("marker");
        const auto dot = key.lastIndexOf('.');
        const auto stem = dot > 0 && dot + 1 < key.size() ? key.left(dot) : key;
        const bool implicit = ((se || vr) && masters.contains(key)) ||
                              (vr && key == "skyrimvr.esm") || (se && creations.contains(stem));
        QString state = "unknown";
        if (marker == "*") state = "starred";
        else if (marker.isNull() && implicit && plugins["status"] == "present") state = "implicit";
        else if (marker == "" && (se || vr) && !implicit) state = "unstarred";
        row.insert("state", state);
        result.append(row);
    }
    return result;
}
}
