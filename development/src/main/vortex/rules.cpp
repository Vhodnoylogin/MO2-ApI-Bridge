#include "deployment.h"
#include <stdexcept>

namespace vortex {
void check(bool ok, const QString& reason) {
    if (!ok) throw std::runtime_error(reason.toStdString());
}

QString required(const QJsonObject& row, const QString& key) {
    const auto value = row.value(key).toString();
    check(!value.isEmpty() && !value.contains(QChar::Null), "Missing or invalid " + key);
    return value;
}

bool flag(const QJsonObject& row, const QString& key) {
    check(row.value(key).isBool(), "Expected a boolean " + key);
    return row.value(key).toBool();
}

QJsonArray array(const QJsonObject& row, const QString& key) {
    check(row.value(key).isArray(), "Expected an array " + key);
    return row.value(key).toArray();
}

QString relative(QString name) {
    name.replace('\\','/');
    check(validMember(name), "Invalid relative deployment path");
    return name;
}

Rules::Rules(const QJsonArray& items) {
    QSet<QString> ids;
    check(items.size() <= 32768, "Mod inventory too large");
    for (const auto& item : items) {
        const auto row = item.toObject();
        Mod mod{required(row,"id"), required(row,"source"), row.value("type").toString(),
                required(row,"name"), flag(row,"enabled"), {}};
        check(row.value("type").isString() && validPart(mod.source) &&
              !ids.contains(folded(mod.id)) && !byFolder.contains(folded(mod.source)), "Ambiguous installation");
        ids.insert(folded(mod.id));
        byFolder.insert(folded(mod.source), mod.id);
        for (const auto& value : array(row,"overrides")) mod.overrides.insert(folded(relative(value.toString())));
        mods.insert(mod.id, mod);
    }
    for (const auto& item : items) {
        const auto row = item.toObject();
        const auto id = required(row, "id");
        if (!mods.value(id).enabled) continue;
        for (const auto& value : array(row, "rules")) {
            const auto rule = value.toObject();
            const auto other = rule.value("other").toString();
            const auto type = required(rule, "type");
            check(type == "before" || type == "after", "Unexpected ordering rule");
            if (!mods.contains(other)) { unresolved.insert(id); continue; }
            if (!mods.value(other).enabled) continue;
            const bool first = type == "before";
            successors[first ? id : other].insert(first ? other : id);
        }
    }
}

const QSet<QString>& Rules::after(const QString& id) {
    auto cached = reachable.constFind(id);
    if (cached != reachable.cend()) return cached.value();
    QSet<QString> seen;
    QStringList pending{id};
    while (!pending.isEmpty()) {
        const auto key = pending.takeLast();
        const auto nodes = successors.constFind(key);
        if (nodes == successors.cend()) continue;
        for (const auto& next : nodes.value()) {
            if (seen.contains(next)) continue;
            pending.append(next);
            seen.insert(next);
        }
    }
    if (reachable.size() >= 256) reachable.clear();
    return *reachable.insert(id, std::move(seen));
}

QJsonObject Rules::prediction(const QStringList& active) {
    QJsonObject value{{"basis","explicit-rules"},{"winner",QJsonValue::Null}};
    if (active.isEmpty()) { value.insert("state","none"); return value; }
    QSet<QString> last(active.cbegin(), active.cend());
    if (last.size() > 1) {
        for (const auto& id : active) {
            if (unresolved.contains(id)) { value.insert("state","unresolved"); return value; }
            const auto& later = after(id);
            if (later.contains(id)) { value.insert("state","cycle"); return value; }
            for (const auto& other : active) {
                if (later.contains(other)) { last.remove(id); break; }
            }
        }
    }
    if (last.size() == 1) {
        value.insert("state", active.size() == 1 ? "single" : "ordered");
        value.insert("winner", *last.cbegin());
    } else value.insert("state","ambiguous");
    return value;
}
}
