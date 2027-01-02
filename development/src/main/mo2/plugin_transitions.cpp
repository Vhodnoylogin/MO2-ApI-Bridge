#include "plugin_transitions.h"
#include "request_values.h"
#include "text.h"
#include <algorithm>

namespace bridge::order {
using research::folded;
namespace {
QStringList sorted(QStringList values) {
    std::sort(values.begin(), values.end(), unicodeLess);
    return values;
}
constexpr auto array = &QJsonArray::fromStringList;
}
QJsonObject pluginStates(const QJsonObject& body, const Catalog& messages) {
    auto values = body.value("set").toObject();
    if (values.isEmpty()) input::invalid(messages("err.needSet"));
    for (const auto& name : values.keys()) {
        if (values.value(name).isNull())
            input::invalid(messages("err.badFlag", {{"key", name}, {"value", "None"}}));
        values.insert(name, input::flag(values, name, messages));
    }
    return values;
}
QJsonObject keyed(const QJsonObject& values) {
    QJsonObject result;
    for (auto it = values.begin(); it != values.end(); ++it) result.insert(it.key().toLower(), it.value());
    return result;
}
Active project(Active active, const QJsonObject& changes) {
    for (auto it = changes.begin(); it != changes.end(); ++it) {
        if (it.value().toBool()) active.insert(folded(it.key()));
        else active.remove(folded(it.key()));
    }
    return active;
}
QJsonArray stateDelta(const QJsonObject& wanted, const QJsonObject& before) {
    QJsonArray result;
    for (auto it = wanted.begin(); it != wanted.end(); ++it) {
        const auto initial = before.value(it.key());
        if (initial.isBool() && initial != it.value()) result.append(QJsonObject{
            {"plugin", it.key()}, {"from", initial}, {"to", it.value()}});
    }
    return result;
}

Dependencies::Dependencies(const QJsonArray& rows) {
    for (const auto& item : rows) {
        const auto row = item.toObject();
        const auto name = row.value("plugin").toString(), key = folded(name);
        if (key.isEmpty() || names.contains(key) || !row.value("active").isBool() ||
            !row.value("masters").isArray()) complete = false;
        names.insert(key, name);
        states.insert(name, row.value("active"));
        QHash<QString, QString> masters;
        for (const auto& m : row.value("masters").toArray()) {
            if (m.toString().isEmpty()) complete = false;
            masters.insert(folded(m.toString()), m.toString());
        }
        for (const auto& parent : sorted(masters.keys())) {
            required[key].append(masters.value(parent));
            users[parent].append(key);
        }
    }
    keys = sorted(names.keys());
}
Active Dependencies::active(const QJsonObject& overrides) const {
    Active result;
    for (const auto& key : keys) {
        const auto name = names.value(key);
        if ((overrides.contains(name) ? overrides.value(name) : states.value(name)).toBool()) result.insert(key);
    }
    return result;
}
QJsonArray Dependencies::conflicts(const Active& before, const Active& after) const {
    QJsonArray broken;
    for (const auto& child : keys) {
        if (!after.contains(child)) continue;
        for (const auto& original : required.value(child)) {
            const auto parent = folded(original);
            if (!after.contains(parent) && (!before.contains(child) || before.contains(parent))) {
                broken.append(QJsonObject{{"plugin", names.value(child)}, {"master", names.value(parent, original)},
                    {"reason", names.contains(parent) ? "inactiveMaster" : "missingMaster"}});
            }
        }
    }
    return broken;
}
QStringList Dependencies::cascade(const QJsonObject& wanted, const Active& memory, const Active& disk) const {
    Active disabled;
    for (auto it = wanted.begin(); it != wanted.end(); ++it) if (!it.value().toBool()) disabled.insert(folded(it.key()));
    // Never join half a dependency edge in memory with its other half on disk.
    Links edges;
    for (auto it = users.begin(); it != users.end(); ++it)
        for (const auto& child : it.value())
            if ((memory.contains(child) && memory.contains(it.key())) || (disk.contains(child) && disk.contains(it.key())))
                edges[it.key()].append(child);
    QStringList result;
    for (const auto& child : sorted((dependents(disabled, edges) - disabled).values()))
        if (!wanted.contains(names.value(child))) result.append(names.value(child));
    return result;
}
std::optional<QJsonArray> Dependencies::ordered(const QJsonArray& changes) const {
    QHash<QString, QJsonObject> byKey;
    for (const auto& item : changes)
        byKey.insert(folded(item.toObject().value("plugin").toString()), item.toObject());
    Links predecessors, next;
    for (auto it = byKey.begin(); it != byKey.end(); ++it) {
        const auto to = it->value("to");
        for (const auto& master : required.value(it.key())) {
            const auto parent = folded(master);
            if (!byKey.contains(parent) || byKey.value(parent).value("to") != to) continue;
            if (to.toBool()) predecessors[it.key()].append(parent);
            else predecessors[parent].append(it.key());
        }
    }
    QHash<QString, int> pending;
    QStringList queue, inserted;
    Active seen;
    for (const auto& key : sorted(byKey.keys())) {
        if (!seen.contains(key)) { inserted.append(key); seen.insert(key); }
        const auto parents = sorted(predecessors.value(key));
        pending.insert(key, int(parents.size()));
        for (const auto& parent : parents) {
            if (!seen.contains(parent)) { inserted.append(parent); seen.insert(parent); }
            next[parent].append(key);
        }
    }
    for (const auto& key : inserted) if (!pending.value(key)) queue.append(key);
    QJsonArray result;
    for (qsizetype i = 0; i < queue.size(); ++i) {
        const auto key = queue.at(i);
        result.append(byKey.value(key));
        for (const auto& target : next.value(key)) if (--pending[target] == 0) queue.append(target);
    }
    if (result.size() != changes.size()) return {};
    return result;
}

Projection::Projection(const Dependencies& graph, const QJsonObject& args, const Catalog& messages,
                       const QJsonValue& saved, const QString& digest, const QString& profile, const QString& folder)
    : wanted(pluginStates(args, messages)) {
    planStates(graph, args, messages, saved, digest, profile, folder);
}
void Projection::planStates(const Dependencies& graph, const QJsonObject& args, const Catalog& messages,
                            const QJsonValue& saved, const QString& digest, const QString& profile, const QString& folder) {
    const bool apply = input::flag(args, "apply", messages);
    const bool cascade = input::flag(args, "cascade", messages);
    const bool durable = apply || cascade;
    QStringList unknown;
    for (const auto& name : wanted.keys()) {
        const auto state = graph.states.value(name);
        if (state.isBool()) before.insert(name, state);
        else unknown.append(name);
    }
    auto plan = stateDelta(wanted, before);
    result = {{"applied", false}, {"changes", plan}, {"unknown", array(unknown)}};
    auto refuse = [&](const QString& code) { result.insert("reason", code); };
    auto inconclusive = [&](const QString& source) {
        refuse("pluginDependenciesUnconfirmed");
        result.insert("dependencySource", source);
        result.insert("dependencyConflicts", QJsonValue::Null);
    };
    if (!unknown.isEmpty()) {
        if (durable) refuse("unknownPlugins");
        return;
    }
    if (!durable && plan.isEmpty()) return;
    if (durable && saved.isUndefined()) {
        refuse("pluginFileUnconfirmed");
        result.insert("failed", true);
        result.insert("persisted", false);
        result.insert("error", messages("err.pluginPersistence"));
        return;
    }
    if (!graph.complete) return inconclusive("memory");
    memory = graph.active();
    if (durable) {
        if (!saved.isObject()) return inconclusive("disk");
        disk = graph.active(saved.toObject());
    }
    if (cascade) {
        const auto added = graph.cascade(wanted, memory, disk);
        auto savedPlan = stateDelta(wanted, saved.toObject());
        for (const auto& name : added) {
            const QJsonObject step{{"plugin", name}, {"from", true}, {"to", false}};
            if (graph.states.value(name) == true) plan.append(step);
            if (saved.toObject().value(name) == true) savedPlan.append(step);
            wanted.insert(name, false);
            before.insert(name, graph.states.value(name));
        }
        result.insert("profile", profile);
        result.insert("profilePath", folder);
        result.insert("pluginsSha256", digest);
        result.insert("cascadeDisabled", array(added));
        result.insert("diskChanges", savedPlan);
        result.insert("changes", plan);
    }
    if (apply) {
        if (args.contains("expectedStates") && !args.value("expectedStates").isObject())
            return refuse("invalidExpectedStates");
        const auto states = args.value("expectedStates").toObject();
        QStringList stale;
        for (auto it = states.begin(); it != states.end(); ++it) {
            if (!before.contains(it.key()) || !it.value().isBool()) return refuse("invalidExpectedStates");
            if (before.value(it.key()) != it.value()) stale.append(it.key());
        }
        if (!stale.isEmpty()) {
            result.insert("stateMismatches", array(stale));
            return refuse("stalePluginStates");
        }
        const auto sha = args.value("expectedPluginsSha256");
        if (!sha.isUndefined() && !sha.isNull() && sha != digest) {
            result.insert("pluginsSha256", digest);
            return refuse("stalePluginFile");
        }
    }
    for (const auto* view : {&memory, &disk}) {
        if (!durable && view == &disk) continue;
        const auto conflicts = graph.conflicts(*view, project(*view, wanted));
        if (!conflicts.isEmpty()) {
            result.insert("dependencyConflicts", conflicts);
            result.insert("dependencySource", view == &memory ? "memory" : "disk");
            return refuse("pluginDependencyConflict");
        }
    }
    if (!durable) return;
    QStringList missing;
    for (const auto& name : wanted.keys()) if (!saved.toObject().contains(name)) missing.append(name);
    if (!missing.isEmpty()) {
        if (!cascade) for (auto& name : missing) name = name.toLower();
        result.insert("file", QJsonObject{{"written", false}, {"notInFile", array(sorted(missing))}});
        return refuse("pluginFileMissingEntries");
    }
    const auto ordered = graph.ordered(plan);
    if (!ordered) return refuse("pluginCascadeCycle");
    result.insert("changes", *ordered);
    approved = apply;
}
}
