#include "forms.h"

namespace research::compat {
Forms::Forms(const LoadOrder& context) : order(context) {
    for (const auto& owner : order.plugins.keys) {
        const auto plugin = order.plugins.at(owner);
        overrides.insert(plugin->overrides);
        for (const auto& id : plugin->entries.keys) {
            const auto& entry = plugin->entries.at(id);
            const Version current{plugin, &entry};
            auto& previous = winners[id];
            if (entry.kind == "NPC_" || entry.kind == "ARMA" || !entry.bindings.isEmpty() || chains.contains(id))
                chains[id].append(current);
            if (previous.entry && !entry.deleted && entry.parsed && !previous.entry->deleted) {
                const auto& attached = previous.entry->attachments;
                for (const auto& script : sorted(attached - entry.attachments))
                    lost[{id, script}] = {previous.plugin, &entry};
            }
            previous = current;
        }
    }
}

QString Forms::status(const Form& id) const {
    const auto plugin = order.plugins.get(id.first);
    if (!plugin) return "unresolved";
    const auto win = overrides.constFind(id);
    if (win != overrides.cend()) return *win ? "present" : "deleted";
    const auto& local = (*plugin)->own;
    const auto entry = local.constFind(id.second);
    if (entry != local.cend()) return *entry ? "present" : "deleted";
    return id.first == "skyrim.esm" && id.second == 0x14 ? "engine" : "missing";
}

const Interface* Scripts::load(const QString& name) {
    const auto existing = loaded.constFind(name);
    if (existing != loaded.cend()) return *existing;
    const auto path = "scripts/" + name + ".pex";
    auto info = assets.extract(path, "interface", decodePex);
    if (info && info->name != name) {
        assets.limits[{"interface", "PEX class differs from filename"}].insert(path);
        info = nullptr;
    }
    loaded.insert(name, info);
    return info;
}

Hierarchy Scripts::hierarchy(const QString& name) {
    const auto existing = parents.constFind(name);
    if (existing != parents.cend()) return *existing;
    Hierarchy result;
    QSet<QString> seen;
    auto key = name;
    while (!key.isEmpty()) {
        if (seen.contains(key) || seen.size() >= 64) { result.limit = "cycle or depth limit"; break; }
        seen.insert(key);
        const auto entry = load(key);
        if (!entry) { result.limit = key; break; }
        for (auto i = entry->properties.cbegin(); i != entry->properties.cend(); ++i)
            if (!result.properties.contains(i.key())) result.properties.insert(i.key(), i.value());
        result.functions.unite(entry->functions);
        key = entry->parent;
    }
    parents.insert(name, result);
    return result;
}

qsizetype Scripts::classesRead() const {
    return std::count_if(loaded.cbegin(), loaded.cend(), [](auto item) { return item != nullptr; });
}
}
