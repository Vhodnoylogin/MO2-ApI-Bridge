#include "forms.h"
#include <map>

namespace research::compat {
namespace {
int propertyType(QString name) {
    const bool array = name.endsWith("[]");
    if (array) name.chop(2);
    const auto base = name == "string" ? 2 : name == "int" ? 3 : name == "float" ? 4 : name == "bool" ? 5 : 1;
    return base + (array ? 10 : 0);
}
struct Problems {
    qsizetype count = 0;
    QJsonArray examples;
    QSet<QString> properties, targets;
    void note(const Form& id, const QString& scope, QJsonObject detail) {
        if (detail.contains("property")) properties.insert(detail.value("property").toString());
        if (detail.contains("target")) targets.insert(detail.value("target").toString());
        if (++count > 6) return;
        detail.insert("form", form(id));
        detail.insert("binding", scope);
        examples.append(detail);
    }
};
using ProblemKey = std::tuple<QString, QString, QString, QString, QString>;

QJsonObject partialBindings(const Plugins& plugins, Findings& out) {
    QJsonObject partial;
    for (const auto& key : plugins.keys) {
        const auto p = plugins.at(key);
        for (const auto& kind : p->partial.keys) {
            const auto& ids = p->partial.at(kind);
            increment(partial, kind.first, ids.size());
            QJsonArray examples;
            for (auto n : ids.mid(0, 3)) examples.append(hex(n));
            out.add("review", "vmad_extension_unknown", p->name, {{"record", kind.first}, {"reason", kind.second},
                    {"count", ids.size()}, {"examples", examples}});
        }
    }
    return partial;
}
}

QJsonObject bindings(const Forms& forms, Assets& assets, Scripts& scripts) {
    auto& out = assets.findings;
    const auto& base = forms.order.base;
    const auto partial = partialBindings(forms.order.plugins, out);
    history(forms, out);
    std::map<ProblemKey, Problems> problems;
    QJsonObject counts;
    for (const auto& id : forms.chains.keys) {
        const auto [file, record] = forms.chains.at(id).last();
        if (record->deleted || !record->parsed) continue;
        for (const auto& binding : record->bindings) {
            const auto& cls = binding.name;
            const auto scope = binding.scope.section(':', 0, 0);
            increment(counts, scope);
            auto issue = [&](const QString& code, QJsonObject evidence = {}) {
                problems[{code, file->name, record->kind, cls, scope}].note(id, binding.scope, std::move(evidence));
            };
            Hierarchy tree;
            if (!assets.contains("scripts/" + cls + ".pex")) {
                if (scope != "direct") issue(scope == "fragment" ? "missing_fragment_script" : "missing_alias_script");
                else increment(counts, base.contains(file->key) ? "missingDirectBase" : "missingDirect");
                tree.limit = cls;
            } else {
                tree = scripts.hierarchy(cls);
                if (!tree.limit.isEmpty() && tree.limit != cls)
                    issue("missing_pex_ancestor", {{"ancestor", tree.limit}});
                if (!binding.function.isEmpty() && tree.limit.isEmpty() && !tree.functions.contains(binding.function))
                    issue("fragment_entry_missing", {{"name", binding.function}});
            }
            for (const auto& prop : binding.properties) {
                increment(counts, "properties");
                const auto declared = tree.properties.constFind(prop.name);
                if (declared == tree.properties.cend()) {
                    if (tree.limit.isEmpty()) issue("undeclared_property", {{"property", prop.name}, {"kind", prop.kind}});
                } else if (!declared->isEmpty() && prop.kind && propertyType(*declared) != prop.kind)
                    issue("property_type_mismatch", {{"property", prop.name}, {"declared", *declared}, {"kind", prop.kind}});
                for (qsizetype i = 0; i < prop.references.size(); ++i) {
                    const auto& [target, alias] = prop.references.at(i);
                    if (empty(target)) continue;
                    increment(counts, "references");
                    const auto status = forms.status(target);
                    if (status == "engine") increment(counts, "engineReferences");
                    else if (status == "missing" && alias == -1 && prop.kind == 1 && prop.name == "playerref" &&
                             target.first == file->key && target.second == 0x14 && file->masters.isEmpty())
                        issue("ambiguous_player_reference", {{"property", prop.name}, {"alias", alias},
                              {"raw", "00000014"}, {"target", form(target)}, {"status", status}});
                    else if (status != "present") {
                        const bool invalid = target.first.isEmpty();
                        issue(invalid ? "invalid_vmad_index" : "missing_vmad_target", {{"property", prop.name},
                            {"index", i}, {"alias", alias}, {"target", invalid ? hex(target.second) : form(target)}, {"status", status}});
                    }
                }
            }
        }
    }
    for (const auto& [key, rows] : problems) {
        const auto& [code, source, kind, cls, scope] = key;
        const bool review = base.contains(folded(source)) || code == "missing_pex_ancestor" ||
                            code == "fragment_entry_missing" || code == "ambiguous_player_reference";
        out.add(review ? "review" : "risk", code, source, {{"record", kind}, {"scriptClass", cls},
                {"scope", scope}, {"count", rows.count}, {"examples", rows.examples},
                {"properties", strings(sorted(rows.properties))}, {"targets", strings(sorted(rows.targets))}});
    }
    counts.insert("classesRead", scripts.classesRead());
    counts.insert("unknownTails", partial);
    return counts;
}
}
