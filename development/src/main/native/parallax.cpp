#include "generator_inputs.h"
#include "observation.h"
#include <QCryptographicHash>
#include <stdexcept>

namespace research {
namespace {
struct Fingerprint {
    QJsonValue crc, digest;
};
struct Mesh {
    qint64 before = 0, after = 0;
    QList<Provider> sources;
};

using Checks = QMap<QString, PinnedInputs::Fingerprint>;
Fingerprint fingerprint(GeneratorEvidence& ev, const Provider* file, const Checks& checks = {}) {
    if (!file) return {};
    const auto path = ev.path(*file);
    try {
        quint32 crc = 0;
        QString digest;
        const auto local = physicalPath(path);
        const auto item = checks.constFind(local);
        if (item == checks.cend()) {
            digest = ev.pins.digest(local, 256 * 1024 * 1024, &crc);
        } else {
            if (!item->error.isEmpty()) throw std::runtime_error(item->error.toStdString());
            crc = item->crc;
            digest = item->digest;
        }
        if (!digest.isEmpty()) return {qint64(crc), digest};
        ev.issue(path, "Missing indexed file", "read", checks.isEmpty());
    } catch (const std::runtime_error& e) {
        ev.issue(path, QString::fromUtf8(e.what()), "read", checks.isEmpty());
    }
    return {};
}

}
QJsonObject meshProvider(const QJsonObject& layer, QJsonValue crc,
                         const QString& archive, const QString& relation) {
    const auto priority = layer.value("priority");
    QJsonObject result{{"source", layer.value("name")}, {"layer", layer.value("kind")}, {"priority", priority},
            {"enabled", priority.isNull() ? layer.value("enabled") : QJsonValue(true)}, {"crc32", crc}};
    if (!archive.isEmpty()) result.insert("archive", archive);
    if (!relation.isEmpty()) result.insert("relation", relation);
    return result;
}

namespace {
QString compare(const QJsonValue& actual, qint64 expected) {
    if (actual.isNull()) return "unresolved";
    return actual.toInteger() == expected ? "matched" : "changed";
}

void addProof(QCryptographicHash& proof, const QJsonValue& value) {
    if (value.isNull()) proof.addData(QByteArrayView("None"));
    else if (value.isString()) proof.addData(value.toString().toUtf8());
    else proof.addData(QByteArray::number(value.toInteger()));
    proof.addData(QByteArrayView("\0", 1));
}

QJsonObject manifest(GeneratorEvidence& ev, Provider layer, const MeshArchives& archives, qsizetype position) {
    const auto path = ev.path(layer);
    const auto& name = ev.source(layer).name;
    QStringList fields, keys;
    const auto raw = ev.json(path, &fields);
    const auto object = raw.toObject();
    if (!raw.isObject()) ev.issue(path, "Expected an object of mesh checksums");
    QHash<QString, Mesh> meshes;
    QSet<QString> seen;
    for (const auto& relative : std::as_const(fields)) {
        QString key;
        try { key = folded(proof::dataPath(relative)); }
        catch (const std::runtime_error&) {
            ev.issue(path, relative + ": VFS expectation requires a bounded, unambiguous Data-relative path");
            continue;
        }
        if (seen.contains(key)) {
            meshes.remove(key);
            ev.issue(path, relative + ": Duplicate mesh");
            continue;
        }
        seen.insert(key);
        const auto value = object.value(relative);
        if (!key.endsWith(".nif") || !value.isObject()) {
            ev.issue(path, relative + ": Invalid mesh");
            continue;
        }
        const auto row = value.toObject();
        const auto before = row.value("crc32original").toInteger(-1);
        const auto after = row.value("crc32patched").toInteger(-1);
        if (before < 0 || before > UINT32_MAX || after < 0 || after > UINT32_MAX) {
            ev.issue(path, relative + ": Invalid CRC32");
            continue;
        }
        meshes.insert(key, Mesh{before, after, {}});
        keys << key;
    }
    // Only use indexed file names, never construct paths from manifest data.
    for (const auto i : std::as_const(ev.ordered)) {
        const auto& src = ev.index.sources.at(i);
        for (const auto& file : src.files) {
            if (!file.key.startsWith("Data/") || !file.key.endsWith(".nif")) continue;
            const auto item = meshes.find(file.key.mid(5));
            if (item != meshes.end()) item->sources.append({i, &file});
        }
    }

    QStringList inputs;
    for (const auto& mesh : std::as_const(meshes)) {
        bool original = false;
        for (const auto& p : mesh.sources) {
            if (ev.layer(p).value("priority").isNull()) break;
            if (p.layer != layer.layer && std::exchange(original, true)) continue;
            inputs << physicalPath(ev.path(p));
        }
    }
    const auto checks = ev.pins.fingerprints(inputs, 256 * 1024 * 1024);
    QJsonObject original, patched, final, origins;
    QJsonArray differences;
    QCryptographicHash proof(QCryptographicHash::Sha256);
    QHash<QString, QJsonArray> groups;
    QStringList rules;
    auto group = [&](const QString& rule) {
        if (!groups.contains(rule)) rules << rule;
        groups[rule].append(differences.size());
    };
    for (const auto& key : std::as_const(keys)) {
        auto entry = meshes.constFind(key);
        if (entry == meshes.cend()) continue;
        const auto& mesh = entry.value();
        const Provider *pg = nullptr, *other = nullptr, *winner = nullptr;
        for (const auto& p : mesh.sources) {
            if (ev.layer(p).value("priority").isNull()) continue;
            if (!winner) winner = &p;
            if (p.layer == layer.layer) pg = &p;
            else if (!other) other = &p;
        }
        const auto output = fingerprint(ev, pg, checks);
        auto current = fingerprint(ev, other, checks);
        QString kind = "unresolved";
        QJsonValue source, inputProvider;
        if (other) {
            kind = "loose";
            source = ev.source(*other).name;
            inputProvider = meshProvider(ev.layer(*other), current.crc);
        } else if (archives.lookup) {
            try {
                if (const auto archive = archives.lookup(key)) {
                    if (archive->archive.isEmpty()) throw std::runtime_error("Invalid archive lookup result");
                    kind = "archive";
                    current.crc = qint64(archive->crc);
                    source = archive->archive;
                    inputProvider = QJsonObject{{"source", QJsonValue::Null}, {"layer", QJsonValue::Null},
                        {"priority", QJsonValue::Null}, {"enabled", QJsonValue::Null},
                        {"crc32", current.crc}, {"archive", source}};
                }
            } catch (const std::runtime_error& e) { ev.issue(key, QString::fromUtf8(e.what()), "read"); }
        }
        const auto old = compare(current.crc, mesh.before);
        const auto built = pg ? compare(output.crc, mesh.after) : QString("missing");
        const auto actual = pg && winner == pg ? output.crc : current.crc;
        const auto last = compare(actual, mesh.after);
        const bool overridden = pg && winner != pg;
        increment(origins, kind);
        increment(original, old);
        increment(patched, built);
        increment(final, last);
        if (overridden) increment(final, "overridden");
        for (const auto& value : {QJsonValue(key), QJsonValue(kind), source, current.digest, current.crc,
                                  output.digest, output.crc})
            addProof(proof, value);
        if (old == "matched" && built == "matched" && !overridden) continue;
        if (old != "matched") group("pg_original_" + old);
        if (built != "matched") group("pg_patched_mismatch");
        if (overridden) group("pg_output_overridden");
        QJsonArray matches;
        for (const auto& p : mesh.sources) {
            if (&p == pg || &p == other) continue;
            const auto crc = fingerprint(ev, &p).crc;
            if (crc.toInteger(-1) != mesh.before) continue;
            auto candidate = meshProvider(ev.layer(p), crc);
            const auto enabled = candidate.value("enabled");
            candidate.insert("relation", enabled.isNull() ? "unlisted" : enabled.toBool() ? "overridden" : "disabled");
            matches.append(candidate);
        }
        differences.append(QJsonObject{{"path", key}, {"original", old}, {"patched", built}, {"winner", last},
            {"origin", kind}, {"originalSource", source}, {"expectedOriginal", mesh.before},
            {"actualOriginal", current.crc}, {"expectedPatched", mesh.after}, {"actualPatched", output.crc},
            {"actualWinner", actual}, {"winnerSource", winner ? QJsonValue(ev.source(*winner).name) : source},
            {"inputProvider", inputProvider}, {"originalMatches", matches},
            {"winnerProvider", winner ? QJsonValue(meshProvider(ev.layer(*winner), actual)) : inputProvider}});
    }
    if (original.contains("unresolved"))
        ev.issue(path, "Original source not established for one or more meshes", "coverage");
    for (const auto& rule : std::as_const(rules)) {
        const auto indices = groups.value(rule);
        ev.finding(rule, name, QString("%1 of %2 validated manifest paths").arg(indices.size()).arg(meshes.size()),
                   {{"pgManifest", position}, {"modelIndices", indices}});
    }
    return {{"source", name}, {"priority", ev.layer(layer).value("priority")}, {"path", path},
            {"total", object.size()}, {"checked", meshes.size()}, {"original", original}, {"patched", patched},
            {"winner", final}, {"origins", origins}, {"differences", differences},
            {"evidenceSha256", QString::fromLatin1(proof.result().toHex())}};
}
}

QJsonObject parallax(GeneratorEvidence& ev, const MeshArchives& archives) {
    const auto issueStart = ev.issues.size();
    const auto alternativeStart = ev.alternatives.size();
    QJsonArray entries;
    for (const auto& layer : ev.files.chains.value(pgManifest))
        entries.append(manifest(ev, layer, archives, entries.size()));
    QJsonObject result{{"archiveLookup", bool(archives.lookup)}, {"matchScope", archives.enrich ? "looseAndBsa" : "loose"},
                       {"manifests", entries}};
    if (archives.enrich) archives.enrich(result, ev);
    bool complete = ev.projectionComplete && ev.alternativesComplete && ev.alternatives.size() == alternativeStart;
    for (auto i = issueStart; i < ev.issues.size(); ++i)
        if (ev.issues.at(i).toObject().value("kind") != "coverage") complete = false;
    result.insert("matchesComplete", complete);
    entries = result.take("manifests").toArray();
    for (qsizetype i = 0; i < entries.size(); ++i) {
        auto item = entries.at(i).toObject();
        const auto rows = item.value("differences").toArray();
        QJsonObject counts;
        qint64 withMatches = 0;
        for (const auto& row : rows) {
            const auto matches = row.toObject().value("originalMatches").toArray();
            QSet<QString> relations;
            for (const auto& p : matches) relations.insert(p.toObject().value("relation").toString());
            for (const auto& kind : std::as_const(relations)) increment(counts, kind);
            if (!matches.isEmpty()) ++withMatches;
        }
        item.insert("matchSummary", QJsonObject{{"paths", rows.size()}, {"withMatches", withMatches}, {"byRelation", counts}});
        entries[i] = item;
    }
    result.insert("manifests", entries);
    return result;
}
}
