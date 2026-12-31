#include "forms.h"
#include <map>

namespace research::compat {
namespace {
using Pair = std::pair<QString, QString>;
struct Examples {
    int count = 0;
    QJsonArray rows;
    QSet<QString> paths;
    void add(const QJsonValue& value, int max) {
        if (++count <= max) rows.append(value);
    }
};
QJsonObject modelHints(const QStringList& paths, const Assets& assets) {
    QJsonObject weights, extension;
    for (const auto& path : paths) {
        if (path.endsWith("_0.nif") || path.endsWith("_1.nif")) {
            const auto other = path.chopped(5) + (path.endsWith("_0.nif") ? "1.nif" : "0.nif");
            if (assets.contains(other)) weights.insert(path, other);
        } else if (!path.endsWith(".nif") && assets.contains(path + ".nif"))
            extension.insert(path, path + ".nif");
    }
    return {{"paths", strings(paths)}, {"count", paths.size()}, {"oppositeWeight", weights}, {"withNifExtension", extension}};
}

void removals(const Forms& forms, Findings& out) {
    using Key = std::pair<Pair, Pair>;
    Ordered<Key, Examples> removed;
    for (const auto& id : forms.lost.keys) {
        const auto [winner, item] = forms.winners.at(id.first);
        if (item->deleted || !item->parsed || item->attachments.contains(id.second)) continue;
        const auto [previous, change] = forms.lost.at(id);
        removed[{{winner->name, previous->name}, {change->kind, id.second}}].add(form(id.first), 3);
    }
    for (const auto& key : std::as_const(removed.keys)) {
        const auto& [source, earlier] = key.first;
        const auto& [kind, script] = key.second;
        const bool vanilla = forms.order.base.contains(folded(earlier));
        const auto& found = removed.at(key);
        out.add(vanilla ? "review" : "risk", vanilla ? "base_script_change" : "script_override", source,
            {{"previous", earlier}, {"record", kind}, {"script", script}, {"count", found.count}, {"examples", found.rows}});
    }
}
}

Content::Content(const Forms& forms, Assets& assets) {
    auto& out = assets.findings;
    const auto& base = forms.order.base;
    removals(forms, out);
    Ordered<QString, Examples> missing;
    Ordered<Pair, Examples> other;
    Ordered<std::pair<QString, bool>, QSet<Pair>> meshes;
    std::map<std::tuple<QString, QString, QString, bool>, QStringList> absent;
    QList<Form> addons;
    QSet<Form> referenced;
    auto unbound = [&](const Form& id, Version owner, const Model& model) {
        const auto& [field, path] = model;
        auto& examples = other[{owner.plugin->name, owner.entry->kind}];
        examples.paths.insert(path);
        examples.add(QJsonObject{{"path", path}, {"form", form(id)}, {"field", field}}, 6);
    };
    for (const auto& id : forms.winners.keys) {
        const auto owner = forms.winners.at(id);
        const auto& item = *owner.entry;
        if (item.deleted) continue;
        increment(kinds, item.kind);
        if (!item.parsed) continue;
        const auto& source = owner.plugin->name;
        const bool original = base.contains(owner.plugin->key);
        if (item.kind == "ARMA" && !item.models.isEmpty() && !original) addons << id;
        for (const auto& script : item.attachments) {
            scripts.insert(script);
            if (!assets.contains("scripts/" + script + ".pex"))
                absent[{script, source, item.kind, original}].append(form(id));
        }
        for (const auto& model : item.models) {
            const auto& [field, path] = model;
            if (!modelRefs.contains(path))
                modelRefs.insert(path, {{"record", item.kind}, {"form", form(id)}, {"field", field}, {"source", source}});
            if (item.kind != "ARMA" && !original && !assets.contains(path)) unbound(id, owner, model);
        }
        if (item.kind != "ARMO") continue;
        for (const auto& target : item.links) {
            referenced.insert(target);
            const auto winner = forms.winners.get(target);
            if (!winner || winner->entry->deleted || winner->entry->kind != "ARMA") {
                missing[source].add(QJsonArray{form(id), form(target)}, 4);
                continue;
            }
            if (!winner->entry->parsed) continue;
            for (const auto& model : winner->entry->models) {
                if (assets.contains(model.second)) continue;
                const auto originalFile = base.contains(target.first) ? forms.order.plugins.get(target.first) : nullptr;
                const auto first = originalFile ? (*originalFile)->entries.get(target) : nullptr;
                const bool inherited = first && first->kind == "ARMA" && first->modelPaths().contains(model.second);
                meshes[{winner->plugin->name, inherited}].insert({model.second, form(target)});
            }
        }
    }
    for (const auto& id : std::as_const(addons)) {
        if (referenced.contains(id)) continue;
        const auto& owner = forms.winners.at(id);
        for (const auto& model : owner.entry->models)
            if (!assets.contains(model.second)) unbound(id, owner, model);
    }
    for (const auto& key : std::as_const(other.keys)) {
        const auto& rows = other.at(key);
        auto detail = modelHints(sorted(rows.paths), assets);
        detail.insert("record", key.second);
        detail.insert("references", rows.count);
        detail.insert("examples", rows.rows);
        out.add("review", "other_model_reference", key.first, detail);
    }
    for (const auto& source : std::as_const(missing.keys)) {
        const auto& rows = missing.at(source);
        out.add("risk", "missing_arma", source, {{"count", rows.count}, {"examples", rows.rows}});
    }
    for (const auto& key : std::as_const(meshes.keys)) {
        auto pairs = meshes.at(key).values();
        std::sort(pairs.begin(), pairs.end());
        QStringList paths;
        QJsonArray rows;
        for (const auto& [path, label] : std::as_const(pairs)) {
            if (paths.isEmpty() || paths.last() != path) paths.append(path);
            if (rows.size() < 4) rows.append(QJsonObject{{"model", path}, {"arma", label}});
        }
        auto detail = modelHints(paths, assets);
        detail.insert("references", pairs.size());
        detail.insert("examples", rows);
        out.add(key.second ? "review" : "risk", key.second ? "base_model_reference" : "missing_model", key.first, detail);
    }
    for (const auto& [key, refs] : absent) {
        const auto& [script, source, kind, original] = key;
        out.add(original ? "review" : "risk", original ? "base_script_unresolved" : "missing_script", script,
                {{"plugin", source}, {"record", kind}, {"count", refs.size()},
                 {"examples", strings(refs.mid(0, 5))}, {"forms", strings(refs)}});
    }
}
}
