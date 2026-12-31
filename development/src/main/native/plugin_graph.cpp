#include "plugin_graph.h"
#include "text.h"
#include <algorithm>
#include <stdexcept>

namespace bridge {
bool unicodeLess(const QString& a, const QString& b) {
    // Python string order is by code point, not UTF-16 code unit.
    const auto limit = std::min(a.size(), b.size());
    for (qsizetype i = 0; i < limit; ++i) {
        if (a.at(i) == b.at(i)) continue;
        const auto x = a.at(i), y = b.at(i);
        if (x.isHighSurrogate() != y.isHighSurrogate()) return !x.isHighSurrogate();
        return x < y;
    }
    return a.size() < b.size();
}

namespace {
using Rows = QHash<QString, QJsonObject>;

Rows index(const QJsonValue& list, const QString& key, bool fold) {
    if (!list.isArray()) throw std::invalid_argument("Invalid snapshot rows");
    Rows result;
    for (const auto& item : list.toArray()) {
        const auto row = item.toObject();
        auto name = row.value(key).toString();
        if (name.isEmpty()) throw std::invalid_argument("Invalid snapshot rows");
        if (fold) name = research::folded(name);
        if (result.contains(name))
            throw std::invalid_argument(fold ? "Ambiguous plugin identities" : "Duplicate snapshot rows");
        result.insert(name, row);
    }
    return result;
}

QJsonArray diff(const QJsonObject& before, const QJsonObject& after, const QString& key) {
    const auto a = index(before.value(key + "s"), key, false), b = index(after.value(key + "s"), key, false);
    QStringList keys;
    for (auto i = a.begin(); i != a.end(); ++i) if (b.value(i.key()) != i.value()) keys.append(i.key());
    for (auto i = b.begin(); i != b.end(); ++i) if (!a.contains(i.key())) keys.append(i.key());
    std::sort(keys.begin(), keys.end(), unicodeLess);
    const auto value = [](const Rows& rows, const QString& key) -> QJsonValue {
        const auto row = rows.constFind(key);
        return row == rows.end() ? QJsonValue(QJsonValue::Null) : QJsonValue(row.value());
    };
    QJsonArray out;
    for (const auto& name : std::as_const(keys))
        out.append(QJsonObject{{"before", value(a, name)}, {"after", value(b, name)}});
    return out;
}

QJsonArray names(const Rows& rows, const QSet<QString>& keys) {
    QStringList result;
    result.reserve(keys.size());
    for (const auto& key : keys) result.append(rows.value(key).value("plugin").toString());
    std::sort(result.begin(), result.end(), unicodeLess);
    return QJsonArray::fromStringList(result);
}

QJsonObject affected(const Rows& rows, const QSet<QString>& mods, const QJsonArray& providers) {
    QSet<QString> active, roots, uncertain;
    for (auto i = rows.begin(); i != rows.end(); ++i) {
        if (i->value("active").toBool()) active.insert(i.key());
        if (mods.contains(i->value("origin").toString())) roots.insert(i.key());
    }
    Links edges;
    for (const auto& key : std::as_const(active))
        for (const auto& value : rows.value(key).value("masters").toArray()) {
            const auto master = research::folded(value.toString());
            if (active.contains(master)) edges[master].append(key);
        }
    const auto disabled = active & roots;
    const auto closure = dependents(disabled, edges);
    QList<QJsonObject> evidence;
    for (const auto& item : providers) {
        auto row = item.toObject();
        const bool valid = mods.contains(row.value("winner").toString());
        QJsonArray other;
        const auto sources = row.value("origins").toArray();
        for (qsizetype i = 1; valid && i < sources.size(); ++i)
            if (!mods.contains(sources.at(i).toString())) other.append(sources.at(i));
        row.insert("alternatives", valid ? QJsonValue(other) : QJsonValue(QJsonValue::Null));
        if (!valid || !other.isEmpty()) uncertain.insert(research::folded(row.value("path").toString()));
        evidence.append(row);
    }
    std::sort(evidence.begin(), evidence.end(), [](const auto& a, const auto& b) {
        return unicodeLess(a.value("path").toString(), b.value("path").toString());
    });
    QJsonArray candidates;
    for (const auto& row : std::as_const(evidence)) candidates.append(row);
    const auto conditional = disabled.intersects(uncertain) ? closure - dependents(disabled - uncertain, edges)
                                                           : QSet<QString>{};
    return {{"sourcePlugins", names(rows, roots)}, {"providerEvidence", candidates},
            {"conditional", names(rows, conditional)}, {"affected", names(rows, closure)},
            {"remainingActive", names(rows, active - closure)},
            {"assumption", "Current origin plugins disappear without replacement. Active master links only."}};
}
}

QSet<QString> dependents(QSet<QString> closure, const Links& edges) {
    auto queue = closure.values();
    while (!queue.isEmpty()) {
        const auto key = queue.takeLast();
        for (const auto& child : edges.value(key)) {
            if (closure.contains(child)) continue;
            closure.insert(child);
            queue.append(child);
        }
    }
    return closure;
}

QJsonObject affectedPlugins(const QJsonArray& plugins, const QSet<QString>& mods, QJsonArray providers) {
    return affected(index(plugins, "plugin", true), mods, providers);
}

QJsonObject changes(const QJsonObject& samples) {
    const auto a = samples.value("before").toObject(), b = samples.value("after").toObject();
    for (const auto& row : {a, b})
        if (row.value("schema").toInt() != 1 || row.value("profile").toString().isEmpty() ||
            row.value("instanceId").toString().isEmpty())
            throw std::invalid_argument("Supply both snapshots from /snapshot");
    return {{"beforeProfile", a.value("profile")}, {"afterProfile", b.value("profile")},
            {"sameInstance", a.value("instanceId") == b.value("instanceId")},
            {"mods", diff(a, b, "mod")}, {"plugins", diff(a, b, "plugin")}};
}

QJsonObject graph(const QString& profile, const QJsonArray& plugins, const QJsonObject& query,
                  const QJsonArray& providers, bool diagnoses) {
    const auto direction = query.value("direction").toString("both");
    const bool byMod = !diagnoses && query.contains("mod"), byPlugin = !diagnoses && query.contains("plugin");
    const auto selected = research::folded(query.value("plugin").toString());
    if (!diagnoses && ((direction != "both" && direction != "masters" && direction != "dependents") ||
        (query.contains("direction") && selected.isEmpty()) || (byMod && byPlugin)))
        throw std::invalid_argument("Select mod or plugin. Direction requires a plugin");
    const auto rows = index(plugins, "plugin", true);
    if (byPlugin && !rows.contains(selected)) throw std::invalid_argument("Unknown plugin");
    QJsonArray edges;
    // Iterate in MO2 load order even though lookup is by case-folded name.
    for (const auto& value : plugins) {
        const auto row = value.toObject();
        const auto plugin = row.value("plugin");
        if (diagnoses && !row.value("active").toBool()) continue;
        const bool from = byPlugin && research::folded(plugin.toString()) == selected;
        for (const auto& master : row.value("masters").toArray()) {
            const auto key = research::folded(master.toString());
            const auto parent = rows.constFind(key);
            if (byPlugin && !((direction != "dependents" && from) || (direction != "masters" && key == selected)))
                continue;
            QJsonObject edge{{"plugin", plugin}, {"mod", row.value("origin")}, {"master", master}};
            if (diagnoses) {
                if (parent == rows.end()) edge.insert("type", "missingMaster");
                else if (!parent->value("active").toBool()) edge.insert("type", "inactiveMaster");
                else if (const auto order = row.value("loadOrder").toInt(-1);
                         order >= 0 && parent->value("loadOrder").toInt(-1) > order) edge.insert("type", "lateMaster");
                else continue;
            } else edge.insert("masterMod", parent == rows.end() ? QJsonValue(QJsonValue::Null) : parent->value("origin"));
            edges.append(edge);
        }
    }
    if (diagnoses) return {{"profile", profile}, {"issues", edges}, {"plugins", rows.size()},
                            {"scope", "active plugin masters and load order"}};
    auto result = byMod ? affected(rows, {query.value("mod").toString()}, providers) : QJsonObject{};
    result.insert("edges", edges);
    result.insert("profile", profile);
    return result;
}
}
