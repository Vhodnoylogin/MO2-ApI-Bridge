#include "inspection.h"
#include "recommendations.h"
#include "saved_profiles.h"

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

QJsonObject review(Assets& assets, const QJsonObject& saved, const QJsonObject& record,
                   PinnedInputs& pins, Installers& installers) {
    const LoadOrder order(assets, record, saved.value("game") == "Skyrim VR");
    assets.mount(saved, order.active.keys, pins);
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
    QJsonObject providers;
    const auto downloads = saved.value("paths").toObject().value("downloads").toString();
    observed.insert("installers", installers.inspect(assets, pins, downloads, providers));
    observed.insert("scriptInterfaces", scriptInterfaces(assets, scripts, providers, order.vr));
    observed.insert("meshes", meshes(assets, content));
    observed.insert("configurations", configurations(assets, forms));
    const auto generated = generators(assets, saved, record, pins, providers);
    observed.insert("resources", assets.report());
    QJsonObject counts;
    const auto findings = assets.findings.ordered(counts);
    assets.verify();
    return {{"profile", assets.profile.name}, {"observed", observed}, {"counts", counts},
            {"findings", findings}, {"generators", generated}};
}
}

QJsonObject compatibility(const QJsonObject& saved) {
    const auto game = saved.value("game").toString();
    if (saved.value("schema") != "mo2-bridge/saved/1" || saved.value("source") != "saved" ||
        !saved.value("complete").isBool() || !saved.value("profiles").isArray()) fail("Expected a Bridge saved/1 export");
    if (game != "Skyrim Special Edition" && game != "Skyrim VR") fail("Only Skyrim SE and Skyrim VR profiles are supported");
    recheckSaved(saved);
    const PhysicalIndex index(saved);
    const auto coverage = index.coverage();
    const auto records = saved.value("profiles").toArray();
    Cache cache;
    Installers installers;
    PinnedInputs pins;
    bool complete = !records.isEmpty() && coverage.value("complete").toBool() && saved.value("complete").toBool();
    QJsonArray reports;
    QJsonObject advice;
    for (qsizetype i = 0; i < index.profiles.size(); ++i) {
        Findings findings;
        Assets assets(index, index.profiles.at(i), cache, findings);
        const auto report = review(assets, saved, records.at(i).toObject(), pins, installers);
        if (report.value("counts").toObject().value("gap").toInteger()) complete = false;
        for (const auto& row : std::as_const(findings.rows)) {
            const auto code = row.value("rule").toString();
            if (!advice.contains(code)) advice.insert(code, recommendations.value(code, fallback));
        }
        reports.append(report);
    }
    pins.releaseFolders();
    index.recheck();
    pins.recheck();
    return {{"schema", "skyrim-autotest/compatibility/1"}, {"game", game}, {"recommendations", advice},
            {"source", "saved"}, {"liveVerified", false}, {"readComplete", complete},
            {"projectionIssues", coverage.value("issues")}, {"profiles", reports}};
}
}
