#include "inspection.h"
#include "crc32.h"

namespace research::compat {
namespace {
quint32 checksum(Bytes data) { return bridge::crc32(data); }

struct Difference {
    qint64 priority;
    QJsonObject row;
    void append(const QJsonObject& provider) {
        auto matches = row.take("originalMatches").toArray();
        matches.append(provider);
        row.insert("originalMatches", matches);
    }
};

void matchArchive(Provider source, const QString& archive, const QString& relation,
                  const QMap<QString, QList<qsizetype>>& wanted,
                  QList<Difference>& differences, GeneratorEvidence& evidence) {
    const auto file = evidence.path(source);
    const auto& layer = evidence.layer(source);
    const auto priority = layer.value("priority").toInteger(-1);
    try {
        LocalMapping view(physicalPath(file), source.file->size, source.file->modified);
        const Archive table(view.bytes());
        for (auto item = wanted.cbegin(); item != wanted.cend(); ++item) {
            const auto member = table.members.constFind(item.key());
            if (member == table.members.cend()) continue;
            std::optional<quint32> actual;
            for (const auto pos : item.value()) {
                auto& difference = differences[pos];
                if (difference.priority == priority) continue;
                try {
                    if (!actual) actual = checksum(member->read(view.bytes()));
                } catch (const std::runtime_error& e) {
                    evidence.issue(file, item.key() + ": " + QString::fromUtf8(e.what()), "read", true);
                    break;
                }
                if (*actual == difference.row.value("expectedOriginal").toInteger())
                    difference.append(meshProvider(layer, qint64(*actual), archive, relation));
            }
        }
        view.verify();
    } catch (const std::runtime_error& e) { evidence.issue(file, QString::fromUtf8(e.what()), "read", true); }
}
}

std::optional<ArchiveInput> MoAssets::lookup(const QString& path) {
    const auto name = normalized(path);
    const auto found = locations.constFind(name);
    if (found == locations.cend()) {
        queries.insert(name, QJsonObject{{"status", "not_found"}});
        return std::nullopt;
    }
    const auto& archive = found->last().archive;
    const auto crc = extract(name, "crc", checksum, 64 << 20, true);
    QJsonObject row{{"status", !crc ? "unreadable" : found->size() > 1 ? "inferred" : "single"},
                    {"archive", archive}, {"crc32", crc ? QJsonValue(qint64(*crc)) : QJsonValue()}};
    if (found->size() > 1) {
        QJsonArray candidates;
        QJsonObject checksums;
        for (const auto& item : found.value()) {
            candidates.append(item.archive);
            if (item.archive == archive) continue;
            const auto other = extract(name, "crc", checksum, 64 << 20, true, item.archive);
            checksums.insert(item.archive, other ? QJsonValue(qint64(*other)) : QJsonValue());
        }
        row.insert("candidates", candidates);
        row.insert("candidateCrc32", checksums);
    }
    queries.insert(name, row);
    if (!crc) fail("Cannot read inferred archive member: " + archive + " / " + name);
    return ArchiveInput{*crc, archive};
}

void MoAssets::mountedMatches(QJsonObject& row, qint64 priority, GeneratorEvidence& evidence) {
    const auto name = row.value("path").toString();
    const auto found = locations.constFind(name);
    if (found == locations.cend()) return;
    auto count = found->size();
    const bool loose = row.value("origin") == "loose";
    if (!loose) {
        const auto& archive = found->at(--count).archive;
        const auto provider = meshProvider(evidence.layer(winner(archive)), row.value("actualOriginal"), archive);
        row.insert("inputProvider", provider);
        const auto chosen = row.value("winnerProvider").toObject();
        if (chosen.isEmpty() || chosen.contains("archive")) row.insert("winnerProvider", provider);
    }
    auto matches = row.take("originalMatches").toArray();
    while (count > 0) {
        const auto& item = found->at(--count);
        const auto ref = winner(item.archive);
        const auto& layer = evidence.layer(ref);
        if (layer.value("priority").toInteger(-1) == priority) continue;
        const auto& result = decode("crc", ref, checksum, name, 64 << 20, &item);
        const auto crc = result.as<quint32>();
        if (!crc) evidence.issue(path(ref), name + ": " + result.error, "read", true);
        else if (*crc == row.value("expectedOriginal").toInteger())
            matches.append(meshProvider(layer, qint64(*crc), item.archive, loose ? "underLoose" : "earlierArchive"));
    }
    row.insert("originalMatches", matches);
}

void MoAssets::enrich(QJsonObject& pg, GeneratorEvidence& evidence) {
    QList<Difference> rows;
    QMap<QString, QList<qsizetype>> wanted;
    auto manifests = pg.take("manifests").toArray();
    for (const auto& manifest : std::as_const(manifests)) {
        const auto data = manifest.toObject();
        const auto priority = data.value("priority").toInteger();
        for (const auto& item : data.value("differences").toArray()) {
            auto row = item.toObject();
            const auto name = row.value("path").toString();
            mountedMatches(row, priority, evidence);
            auto entry = queries.find(name);
            if (entry != queries.end() && row.value("origin") != "loose") {
                auto choice = entry.value();
                if (choice.value("status") == "inferred" && row.value("original") == "changed") {
                    QJsonObject others;
                    bool any = false;
                    const auto candidates = choice.value("candidateCrc32").toObject();
                    for (auto i = candidates.begin(); i != candidates.end(); ++i) {
                        const auto other = i.value();
                        const auto matches = other.isNull() ? QJsonValue() : QJsonValue(other == row.value("expectedOriginal"));
                        others.insert(i.key(), QJsonObject{{"crc32", other}, {"matches", matches}});
                        any |= matches.toBool();
                    }
                    row.insert("lowerArchives", others);
                    choice.insert("matchesAlternative", any);
                    entry->insert("matchesAlternative", any || entry->value("matchesAlternative").toBool());
                }
                row.insert("archiveEvidence", choice);
            }
            wanted[name].append(rows.size());
            rows.append({priority, std::move(row)});
        }
    }
    // Never mount an alternative while looking for the historical original.
    if (!wanted.isEmpty()) {
        QMap<QString, QList<Provider>> alternatives;
        for (auto i : std::as_const(evidence.ordered)) {
            for (const auto& file : index.sources.at(i).files) {
                if (!file.key.startsWith("Data/") || !file.key.endsWith(".bsa")) continue;
                const auto key = file.key.mid(5);
                if (evidence.archiveNames.contains(key)) alternatives[key].append({i, &file});
            }
        }
        for (auto it = alternatives.cbegin(); it != alternatives.cend(); ++it) {
            const auto first = files.first(it.key());
            for (const auto& source : it.value()) {
                const bool visible = first && first->file == source.file;
                if (visible && mounts.contains(it.key())) continue;
                const auto enabled = evidence.layer(source).value("enabled");
                const auto relation = visible ? "unmounted" : enabled.isNull() ? "unlisted" :
                                      enabled.toBool() ? "overriddenArchive" : "disabled";
                matchArchive(source, it.key(), relation, wanted, rows, evidence);
            }
        }
    }
    qsizetype offset = 0;
    for (qsizetype i = 0; i < manifests.size(); ++i) {
        auto data = manifests.at(i).toObject();
        const auto size = data.value("differences").toArray().size();
        QJsonArray differences;
        for (qsizetype j = 0; j < size; ++j) differences.append(rows.at(offset++).row);
        data.insert("differences", differences);
        manifests[i] = data;
    }
    QJsonObject statuses, ambiguous;
    for (auto i = queries.cbegin(); i != queries.cend(); ++i) {
        increment(statuses, i->value("status").toString());
        if (i->contains("candidates")) ambiguous.insert(i.key(), i.value());
    }
    pg.insert("manifests", manifests);
    pg.insert("archiveStatus", statuses);
    pg.insert("archiveResolution", "inferred from INI, edition and active plugin order");
    pg.insert("multipleArchives", ambiguous);
}

MeshArchives MoAssets::archiveReader() {
    return {[this](const QString& path) { return lookup(path); },
            [this](QJsonObject& pg, GeneratorEvidence& ev) { enrich(pg, ev); }};
}
}
