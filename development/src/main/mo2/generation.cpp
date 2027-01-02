#include "inspection.h"
#include "observation.h"
#include "recommendations.h"

namespace research::compat {
namespace {
QJsonArray take(const QJsonArray& rows, qsizetype limit) {
    QJsonArray result;
    for (qsizetype i = 0; i < qMin(rows.size(), limit); ++i) result.append(rows.at(i));
    return result;
}

QJsonValue version(const QJsonObject& providers, const QString& key) {
    const auto label = providers.value(key).toObject().value("version").toString();
    return label.isEmpty() ? QJsonValue() : QJsonValue(label);
}

QJsonArray packageLabels(const QJsonArray& layers, const QJsonObject& providers, QSet<QString>& candidates) {
    QJsonArray result;
    for (const auto& layer : layers) {
        auto item = layer.toObject();
        const auto name = item.value("name").toString();
        const auto key = folded(name);
        for (const auto word : {"nemesis", "fnis", "pandora", "dyndolod", "texgen", "synthesis", "bodyslide"})
            if (key.contains(word)) candidates.insert(name);
        if (item.value("kind") == "mod") item.insert("packageVersion", version(providers, name));
        const auto covered = item.value("overriddenBy").toObject();
        if (!covered.isEmpty()) {
            QJsonObject versions;
            for (const auto& source : covered.keys()) versions.insert(source, version(providers, source));
            item.insert("overriddenByVersions", versions);
        }
        result.append(item);
    }
    return result;
}

void behaviorHistory(const QJsonArray& game, const QJsonArray& other, const QSet<QString>& candidates, Findings& out) {
    QList<QJsonObject> rows;
    for (const auto& input : {game, other})
        for (const auto& item : input) rows.append(item.toObject());
    std::stable_sort(rows.begin(), rows.end(), [](const auto& a, const auto& b) {
        return a.value("path").toString() < b.value("path").toString();
    });
    Ordered<std::pair<QString, QString>, int> overrides;
    for (const auto& row : std::as_const(rows)) {
        const auto winner = row.value("source").toString();
        if (candidates.contains(winner)) continue;
        const auto chain = row.value("providers").toArray();
        for (qsizetype i = 1; i < chain.size(); ++i) {
            const auto lower = chain.at(i).toString();
            if (candidates.contains(lower)) ++overrides[{lower, winner}];
        }
    }
    for (const auto& key : std::as_const(overrides.keys))
        out.add("review", "behavior_output_shadowed", key.first, {{"winner", key.second}, {"count", overrides.at(key)}});
}

void alternatives(const GeneratorEvidence& ev, Findings& out, const QJsonObject& body) {
    QSet<QString> paths, valid;
    QList<qsizetype> target;
    for (qsizetype i = 0; i < out.rows.size(); ++i) {
        const auto& row = out.rows.at(i);
        const auto code = row.value("rule");
        if (code != "missing_model" && code != "other_model_reference" &&
            code != "base_model_reference" && code != "missing_texture") continue;
        target << i;
        for (const auto& path : row.value("paths").toArray()) paths.insert(path.toString());
    }
    if (paths.isEmpty()) return;
    for (const auto& path : std::as_const(paths)) {
        try { valid.insert(folded(proof::dataPath(path))); }
        catch (const std::runtime_error&) {} // A malformed declaration must never be used for a file lookup.
    }
    QHash<QString, QJsonArray> layers, projects;
    for (const auto i : ev.ordered) {
        const auto& layer = ev.layers.at(i);
        for (const auto& file : ev.index.sources.at(i).files) {
            if (!file.key.startsWith("Data/")) continue;
            const auto key = file.key.mid(5);
            if (valid.contains(key)) layers[key].append(QJsonObject{{"source", layer.value("name")}, {"enabled", layer.value("enabled")}});
        }
    }
    for (const auto& value : body.value("projects").toArray()) {
        const auto project = value.toObject();
        for (const auto& path : project.value("outputs").toArray()) {
            const auto key = path.toString();
            if (!paths.contains(key)) continue;
            QJsonObject fields;
            for (const auto field : {"source", "enabled", "selected", "path"})
                fields.insert(field, project.contains(field) ? project.value(field) : QJsonValue());
            projects[key].append(fields);
        }
    }
    for (auto i : std::as_const(target)) {
        auto& row = out.rows[i];
        QJsonObject detail;
        bool known = true;
        qsizetype count = 0;
        for (const auto& value : row.value("paths").toArray()) {
            const auto path = value.toString();
            known &= valid.contains(path);
            count += layers.contains(path);
            if (layers.contains(path) || projects.contains(path))
                detail.insert(path, QJsonObject{{"layers", layers.value(path)}, {"projects", projects.value(path)}});
        }
        row.insert("sourceLookup", known);
        row.insert("alternatives", detail);
        row.insert("pathsWithLooseAlternative", count);
        if (row.value("rule") == "missing_texture") {
            qsizetype linked = 0;
            for (const auto& path : row.value("referencedPaths").toArray()) linked += layers.contains(path.toString());
            row.insert("linkedWithLooseAlternative", linked);
        }
    }
}
}

QJsonObject generators(MoAssets& assets, const PhysicalIndex& index, const QJsonObject& saved, const QJsonObject& record,
                       PinnedInputs& pins, const QJsonObject& providers) {
    auto& out = assets.findings;
    GeneratorEvidence ev(index, assets.profile, saved, record, pins);
    const auto evidence = ev.inspect(assets.archiveReader());
    const auto& name = assets.profile.name;
    const auto issues = evidence.value("issues").toArray();
    if (!evidence.value("readComplete").toBool()) out.add("gap", "generator_read", name, {{"issues", issues}});
    else if (!evidence.value("complete").toBool())
        out.add("review", "generator_coverage", name, {{"count", issues.size()}, {"examples", take(issues, 4)}});
    for (const auto& item : evidence.value("findings").toArray()) {
        auto fields = item.toObject();
        const auto rule = fields.take("rule").toString();
        const auto subject = fields.take("subject").toString();
        out.add(generatorRisks.contains(rule) ? "risk" : "review", rule, subject, fields);
    }
    const auto inactive = evidence.value("alternativeIssues").toArray();
    if (!inactive.isEmpty())
        out.add("review", "generator_alternative_unreadable", name, {{"count", inactive.size()}, {"examples", take(inactive, 6)}});
    const auto behaviors = evidence.value("behaviors").toObject();
    const auto game = behaviors.value("game").toArray(), other = behaviors.value("otherMeshes").toArray();
    QSet<QString> candidates;
    const auto layers = packageLabels(evidence.value("layers").toArray(), providers, candidates);
    behaviorHistory(game, other, candidates, out);
    QJsonObject counts;
    for (const auto& item : game) increment(counts, item.toObject().value("source").toString());
    auto body = evidence.value("bodyslide").toObject();
    alternatives(ev, out, body);
    const auto projects = body.take("projects").toArray().size();
    const auto outputs = body.take("outputs").toObject().size();
    body.insert("projectCount", projects);
    body.insert("outputCount", outputs);
    QJsonObject result{{"candidates", strings(sorted(candidates))}, {"behaviorFiles", game.size()}, {"sources", counts},
        {"otherBehaviorFiles", other.size()}, {"inputDocuments", evidence.value("documents").toArray().size()},
        {"layers", layers}, {"bodyslide", body}, {"freshness", "per-manifest-only"}};
    for (const auto key : {"complete", "readComplete", "issues", "schema", "behaviors", "alternativesComplete",
                           "alternativeIssues", "settings", "pluginBindings", "pandora", "pg"})
        result.insert(key, evidence.value(key));
    return result;
}
}
