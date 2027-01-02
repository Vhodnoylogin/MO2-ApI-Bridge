#include "inspection.h"
#include "saved_profiles.h"

namespace research::compat {
namespace {
ArchivePlan archivePlan(const QJsonObject& saved, const Projection& profile, PinnedInputs& pins) {
    const auto paths = saved.value("paths").toObject();
    const auto vr = saved.value("game") == "Skyrim VR";
    const auto folder = childPath(paths.value("profiles").toString(), profile.name);
    ArchivePlan plan;
    try {
        plan.primary = primaryOrder(paths.value("game").toString(), folder, vr, pins);
        for (const auto& line : archiveLines(childPath(folder, "archives.txt"), pins)) plan.hints.insert(line.trimmed());
    } catch (const std::runtime_error& e) {
        plan = {};
        plan.error = QString::fromUtf8(e.what());
    }
    return plan;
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
        MoAssets assets(index, index.profiles.at(i), cache, findings);
        const auto record = records.at(i).toObject();
        const auto downloads = saved.value("paths").toObject().value("downloads").toString();
        const auto report = review(assets, {game == "Skyrim VR", record, archivePlan(saved, assets.profile, pins), {},
            [&](QJsonObject& providers) { return installers.inspect(assets, pins, downloads, providers); },
            [&](const QJsonObject& providers) { return generators(assets, index, saved, record, pins, providers); }});
        collectAdvice(findings, advice);
        if (report.value("counts").toObject().value("gap").toInteger()) complete = false;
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
