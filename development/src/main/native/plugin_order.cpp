#include "plugin_order.h"
#include "reader_version.h"

namespace research::compat {
namespace {
qsizetype line(const QJsonObject& row, const char* key) { return row.value(key).toInteger(); }
QJsonArray examples(const QList<quint32>& ids, qsizetype limit) {
    QJsonArray result;
    for (qsizetype i = 0; i < qMin(ids.size(), limit); ++i) result.append(hex(ids.at(i)));
    return result;
}
}

LoadOrder::LoadOrder(Assets& assets, const QJsonObject& record, bool isVr) : vr(isVr), base(primaryMasters) {
    if (vr) base.insert("skyrimvr.esm");
    order(record, assets.findings);
    for (const auto& key : sorted(base))
        if (!assets.files.first(key) && !active.contains(key)) assets.findings.add("error", "primary_file_missing", key);
    inspect(assets);
    dependencies(assets.findings);
}

void LoadOrder::order(const QJsonObject& record, Findings& out) {
    const auto profile = record.value("profile").toString();
    if (!record.value("complete").toBool()) out.add("gap", "partial_documents", profile);
    const auto rows = record.value("plugins").toArray();
    QJsonArray unresolved, explicitBase;
    for (const auto& value : rows) {
        const auto row = value.toObject();
        const auto state = row.value("state");
        const auto name = row.value("plugin").toString();
        const auto key = folded(name);
        const auto marked = line(row, "pluginsLine"), position = line(row, "loadOrderLine");
        if (state == "unknown") {
            unresolved.append(name);
            unknown.insert(key);
            if (base.contains(key) && row.value("marker") == "" && marked && position)
                explicitBase.append(QJsonObject{{"plugin", name}, {"pluginsLine", marked}, {"loadOrderLine", position}});
        }
        if (state != "starred" && state != "implicit") continue;
        if (active.contains(key)) out.add("error", "duplicate_active", name);
        if (!position) out.add("gap", "missing_load_order", name);
        if (state == "starred" && !marked) out.add("gap", "missing_star_line", name);
        active[key] = row;
    }
    if (!active.size()) out.add("gap", "no_active_order", profile);
    if (!unresolved.isEmpty()) {
        QJsonObject details{{"files", unresolved}};
        if (!explicitBase.isEmpty()) details.insert("unstarredPrimaries", explicitBase);
        out.add("gap", "unknown_state", profile, details);
    }
    auto absent = base;
    for (const auto& key : std::as_const(active.keys)) absent.remove(key);
    if (!absent.isEmpty()) out.add("gap", "missing_primary_order", profile, {{"files", strings(sorted(absent))}});
    auto by = [this](const char* field) {
        return [this, field](const QString& a, const QString& b) {
            const auto l = line(active.at(a), field), r = line(active.at(b), field);
            return l && (!r || l < r);
        };
    };
    std::stable_sort(active.keys.begin(), active.keys.end(), by("loadOrderLine"));
    QStringList marked;
    for (const auto& key : std::as_const(active.keys)) {
        const auto& row = active.at(key);
        if (line(row, "pluginsLine") && line(row, "loadOrderLine") && row.value("state") == "starred") marked << key;
    }
    auto byPlugins = marked;
    std::stable_sort(byPlugins.begin(), byPlugins.end(), by("pluginsLine"));
    for (qsizetype i = 0; i < marked.size(); ++i) {
        if (marked.at(i) == byPlugins.at(i)) continue;
        out.add("gap", "order_disagreement", profile,
                {{"loadorder", active.at(marked.at(i)).value("plugin")}, {"plugins", active.at(byPlugins.at(i)).value("plugin")}});
        break;
    }
}

void LoadOrder::inspect(Assets& assets) {
    Ordered<QString, Provider> projected;
    QList<Provider> inactive;
    const auto& layers = assets.profile.layers;
    const QSet<qsizetype> enabled(layers.cbegin(), layers.cend());
    for (qsizetype i = 0; i < assets.index.sources.size(); ++i) {
        for (const auto& file : assets.index.sources.at(i).files) {
            if (!file.key.startsWith("Data/") || file.key.count('/') != 1 || !pluginFile(file.key)) continue;
            if (!enabled.contains(i)) { inactive.append({i, &file}); continue; }
            const auto key = file.key.mid(5);
            const auto chosen = assets.files.first(key);
            if (!chosen || chosen->file != &file) { ++shadowed; continue; }
            projected[key] = *chosen;
        }
    }
    selected = projected.size();
    disabled = inactive.size();
    for (const auto& key : std::as_const(active.keys)) {
        const auto source = projected.get(key);
        if (!source) {
            assets.findings.add("error", "active_file_missing", active.at(key).value("plugin").toString());
            continue;
        }
        const auto p = assets.read("plugin", *source, [&](Bytes data) { return Plugin(data, source->file->relative, true); });
        if (!p) continue;
        plugins[key] = p;
        if (!p->badIds.isEmpty())
            assets.findings.add("error", "light_formid_overflow", p->name, {{"count", p->badIds.size()},
                {"examples", examples(p->badIds, 256)}, {"provider", assets.source(*source)}});
        for (const auto& reason : p->gaps.keys) {
            const auto& ids = p->gaps.at(reason);
            assets.findings.add("gap", "record_unknown", p->name,
                                {{"count", ids.size()}, {"reason", reason}, {"examples", examples(ids, 3)}});
        }
    }
    auto inventory = [&](Provider source) {
        const auto p = assets.read("inventory", source, [&](Bytes data) { return Plugin(data, source.file->relative, false); });
        if (!p || p->badIds.isEmpty()) return;
        const auto& layer = assets.index.sources.at(source.layer);
        const auto it = assets.profile.states.constFind(folded(layer.name));
        const QJsonValue status = layer.kind != "mod" ? QJsonValue(true) :
            it == assets.profile.states.cend() ? QJsonValue() : QJsonValue(*it);
        assets.findings.add("review", "inactive_light_formid_overflow", p->name,
                            {{"count", p->badIds.size()}, {"provider", layer.name}, {"layer", status}});
    };
    for (const auto& key : std::as_const(projected.keys)) if (!active.contains(key)) inventory(projected.at(key));
    for (const auto& source : std::as_const(inactive)) inventory(source);
}

void LoadOrder::dependencies(Findings& out) {
    for (const auto& key : std::as_const(plugins.keys)) {
        const auto plugin = plugins.at(key);
        const auto pos = line(active.at(key), "loadOrderLine");
        for (const auto& master : plugin->masters) {
            ++edges;
            const QJsonObject fields{{"master", master}};
            if (!active.contains(master)) {
                if (unknown.contains(master)) out.add("gap", "unknown_master_state", plugin->name, fields);
                else out.add("error", "inactive_master", plugin->name, fields);
            } else if (!plugins.contains(master)) out.add("gap", "unreadable_master", plugin->name, fields);
            else if (pos && line(active.at(master), "loadOrderLine") >= pos)
                out.add("error", "late_master", plugin->name, fields);
        }
    }
}
}
