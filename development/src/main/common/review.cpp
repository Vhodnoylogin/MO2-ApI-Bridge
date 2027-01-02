#include "review.h"
#include "recommendations.h"

namespace research::compat {
namespace {
void looseDeclarations(Assets& assets, const Content& content, QJsonObject& observed) {
    qsizetype loose = 0, parsed = 0, unusual = 0;
    for (const auto& script : sorted(content.scripts)) {
        const auto path = "scripts/" + script + ".pex";
        const auto entry = assets.files.first(path);
        if (!entry) continue;
        ++loose;
        if (entry->file->size > (16 << 20)) {
            assets.findings.add("gap", "oversized_script", path);
            continue;
        }
        const auto layout = assets.read("pex", *entry, [&](Bytes bytes) { return pexLayout(bytes, script); });
        if (!layout) continue;
        ++parsed;
        if (*layout != "standard") {
            ++unusual;
            assets.findings.add("review", "nonstandard_pex_size", path,
                                {{"layout", *layout}, {"provider", assets.source(*entry)}});
        }
    }
    observed.insert("loosePex", loose);
    observed.insert("parsedPex", parsed);
    observed.insert("nonstandardPex", unusual);
}

}

QJsonObject review(Assets& assets, const ReviewInput& input) {
    const auto& record = input.record;
    const LoadOrder order(assets, record, input.vr);
    assets.mount(input.archives, order.active.keys, input.vr);
    const Forms forms(order);
    const Content content(forms, assets);
    Scripts scripts(assets);
    QJsonObject observed{{"active", order.active.size()}, {"states", record.value("pluginCounts")},
        {"parsed", order.plugins.size()}, {"masters", order.edges}, {"projected", order.selected},
        {"inactiveLayers", order.disabled}, {"shadowed", order.shadowed}, {"rootCandidates", assets.roots},
        {"archiveIndexes", assets.mounts.size()}, {"archiveCandidates", assets.mounts},
        {"inferredArchiveOrder", strings(assets.order)}, {"records", content.kinds},
        {"vmad", bindings(forms, assets, scripts)}, {"scriptBindings", content.scripts.size()}, {"dlls", assets.dlls.size()}};
    looseDeclarations(assets, content, observed);
    distributionIssues(forms, assets, observed);
    auto providers = input.packages;
    if (input.inspectInstallers) observed.insert("installers", input.inspectInstallers(providers));
    observed.insert("scriptInterfaces", scriptInterfaces(assets, scripts, providers, order.vr));
    observed.insert("meshes", meshes(assets, content));
    observed.insert("configurations", configurations(assets, forms));
    const auto generated = input.inspectGenerators ? input.inspectGenerators(providers) : QJsonObject{};
    observed.insert("resources", assets.report());
    QJsonObject counts;
    const auto findings = assets.findings.ordered(counts);
    assets.verify();
    QJsonObject result{{"profile", assets.profile.name}, {"observed", observed}, {"counts", counts},
                       {"findings", findings}};
    if (input.inspectGenerators) result.insert("generators", generated);
    return result;
}

void collectAdvice(const Findings& findings, QJsonObject& advice) {
    for (const auto& row : std::as_const(findings.rows)) {
        const auto code = row.value("rule").toString();
        if (!advice.contains(code)) advice.insert(code, recommendations.value(code, fallback));
    }
}
}
