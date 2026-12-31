#include "forms.h"
#include <map>

namespace research::compat {
namespace {
using PropertyKey = std::pair<std::pair<QString, QString>, QString>;
using Properties = Ordered<PropertyKey, const Property*>;
Properties properties(const Entry& item) {
    Properties rows;
    for (const auto& binding : item.bindings)
        for (const auto& prop : binding.properties)
            rows[{{binding.scope, binding.name}, prop.name}] = &prop;
    return rows;
}

QJsonValue reference(const Form& id) { return empty(id) ? QJsonValue() : QJsonValue(form(id)); }
QJsonValue display(const Property& prop) {
    if (prop.kind == 1 && !prop.references.isEmpty()) {
        const auto& [id, alias] = prop.references.first();
        return QJsonObject{{"target", reference(id)}, {"alias", alias}};
    }
    if (prop.kind >= 3 && prop.kind <= 5 && !prop.values.isEmpty())
        return QString::fromLatin1(prop.values.first().toHex());
    return QJsonObject{{"kind", prop.kind}, {"elements", prop.references.size() + prop.values.size()}};
}

QJsonObject snapshot(const Npc& npc, size_t field) {
    return {{"value", reference(npc.refs[field])}, {"template", reference(npc.refs[2])},
            {"inheritTraits", npc.traits ? QJsonValue(*npc.traits) : QJsonValue()}};
}

void audio(const Plugins& plugins, Findings& out) {
    static const QSet<quint32> types{tag("SNDR"), tag("SOUN"), tag("SNCT"), tag("SOPM"), tag("ASPC"), tag("FSTP"), tag("IPDS")};
    QHash<QString, qsizetype> positions;
    QHash<QString, QSet<Form>> sounds;
    for (const auto& key : plugins.keys) {
        positions.insert(key, positions.size());
        const auto& changes = plugins.at(key)->overrides;
        for (auto it = changes.cbegin(); it != changes.cend(); ++it)
            if (types.contains(it.value())) sounds[key].insert(it.key());
    }
    for (const auto& key : plugins.keys) {
        if (!sounds.contains(key)) continue;
        const auto plugin = plugins.at(key);
        QStringList before;
        for (const auto& b : plugin->masters) {
            if (!sounds.contains(b)) continue;
            for (const auto& a : std::as_const(before)) {
                if (positions.value(a) <= positions.value(b)) continue;
                const auto common = sounds.value(a) & sounds.value(b);
                const auto linked = common & sounds.value(key);
                if (linked.isEmpty()) continue;
                auto omitted = (common - linked).values();
                std::sort(omitted.begin(), omitted.end());
                QJsonArray examples;
                for (const auto& id : omitted.mid(0, 4)) examples.append(form(id));
                out.add("review", "sound_patch_master_order", plugin->name, {{"declared", QJsonArray{a, b}},
                    {"loaded", QJsonArray{b, a}}, {"shared", common.size()}, {"patchOverrides", linked.size()},
                    {"count", omitted.size()}, {"examples", examples}});
            }
            before.append(b);
        }
    }
}

using ChangeKey = std::tuple<QString, QString, QString, QString, QString, QString, bool>;
struct Changes {
    QJsonArray examples, forms, returned;
    qsizetype count = 0;
    void record(const QJsonObject& entry) {
        if (++count <= 8) examples.append(entry);
        if (entry.contains("returnsToFirst")) {
            forms.append(entry.value("form"));
            if (entry.value("returnsToFirst").toBool()) returned.append(entry.value("form"));
        }
    }
};
}

void history(const Forms& forms, Findings& out) {
    audio(forms.order.plugins, out);
    std::map<ChangeKey, Changes> groups;
    for (const auto& id : forms.chains.keys) {
        const auto& chain = forms.chains.at(id);
        if (chain.size() < 2) continue;
        const auto& last = chain.last();
        if (last.entry->deleted || !last.entry->parsed) continue;
        const auto& winner = last.plugin->name;
        if (last.entry->kind == "ARMA") {
            const auto finalPaths = last.entry->modelPaths();
            const bool changed = std::any_of(chain.begin(), chain.end(), [&](Version v) { return v.entry->modelPaths() != finalPaths; });
            if (changed) {
                QJsonArray versions;
                for (const auto& [owner, entry] : chain)
                    versions.append(QJsonObject{{"plugin", owner->name}, {"paths", strings(entry->modelPaths())}, {"deleted", entry->deleted}});
                groups[{"armor_model_history", winner, id.first, "ARMA", "model", "paths", true}].record(
                    {{"form", form(id)}, {"versions", versions}});
            }
        }
        for (qsizetype i = 1; i < chain.size(); ++i) {
            const auto& [oldFile, before] = chain.at(i - 1);
            const auto& [file, after] = chain.at(i);
            if (before->deleted || after->deleted || !before->parsed || !after->parsed) continue;
            if (before->npc && after->npc && file == last.plugin) {
                for (size_t j = 0; j < 2; ++j) {
                    if (before->npc->refs[j] == after->npc->refs[j]) continue;
                    QJsonArray history;
                    for (const auto& [owner, version] : chain) {
                        if (version->deleted || !version->npc) continue;
                        auto row = snapshot(*version->npc, j);
                        row.insert("plugin", owner->name);
                        history.append(row);
                    }
                    const auto equal = history.first().toObject().value("value") == history.last().toObject().value("value");
                    groups[{"npc_override", winner, oldFile->name, "NPC_", "", j ? "VTCK" : "RNAM", true}].record(
                        {{"form", form(id)}, {"editor", after->editor.isEmpty() ? before->editor : after->editor},
                         {"before", snapshot(*before->npc, j)}, {"after", snapshot(*after->npc, j)},
                         {"history", history}, {"returnsToFirst", equal}});
                }
            }
            if (before->bindings.isEmpty() || after->bindings.isEmpty()) continue;
            const auto prev = properties(*before), next = properties(*after);
            for (const auto& key : prev.keys) {
                const auto current = next.get(key);
                if (!current || *prev.at(key) == **current) continue;
                groups[{"vmad_value_change", file->name, oldFile->name, after->kind, key.first.second,
                        key.second, file == last.plugin}].record(
                    {{"form", form(id)}, {"scope", key.first.first}, {"before", display(*prev.at(key))}, {"after", display(**current)}});
            }
        }
    }
    for (const auto& [key, rows] : groups) {
        const auto& [code, source, earlier, kind, script, field, last] = key;
        QJsonObject details{{"previous", earlier}, {"record", kind}, {"scriptClass", script}, {"field", field},
                            {"finalOverride", last}, {"count", rows.count}, {"examples", rows.examples}};
        if (code == "npc_override") {
            details.insert("forms", rows.forms);
            details.insert("returned", rows.returned);
        }
        out.add("review", code, source, details);
    }
}
}
