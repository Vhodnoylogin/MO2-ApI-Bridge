#include "saved_plugins.h"
#include <QHash>
#include <QSet>

#include <algorithm>

namespace research {
namespace {
// Qt simple case folding does not expand names such as Straße to strasse.
QString folded(const QString& name) {
    struct Mapping { char32_t code; char32_t text[4]; };
    static constexpr Mapping mappings[] = {
#include "casefold.inc"
    };
    QString key;
    key.reserve(name.size());
    for (char32_t ch : name.toUcs4()) {
        if (ch < 128) {
            key.append(QChar(static_cast<char16_t>(ch >= 'A' && ch <= 'Z' ? ch + 32 : ch)));
            continue;
        }
        auto it = std::lower_bound(std::begin(mappings), std::end(mappings), ch,
            [](const Mapping& m, char32_t value) { return m.code < value; });
        if (it != std::end(mappings) && it->code == ch) key += QString::fromUcs4(it->text);
        else key += QString::fromUcs4(&ch, 1);
    }
    return key;
}
}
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
