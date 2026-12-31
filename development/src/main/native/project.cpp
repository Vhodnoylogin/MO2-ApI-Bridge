#include "profile_layers.h"
#include "text.h"
#include <algorithm>
#include <stdexcept>

namespace research {
namespace {
using Selection = QHash<QString, QStringList>;

Selection wanted(const QJsonValue& requested, bool vfs) {
    Selection result;
    if (requested.isUndefined()) return result;
    const auto paths = requested.toArray();
    if (paths.isEmpty() || paths.size() > 256) throw std::runtime_error("Expected 1 to 256 paths");
    for (const auto& value : paths) {
        const auto raw = value.toString();
        const auto parts = QString(raw).replace('\\', '/').split('/');
        if (raw.toUtf8().size() > 1024 || parts.size() < 2 ||
            (parts.first() != "Data" && (vfs || parts.first() != "Root")) ||
            !std::all_of(parts.cbegin(), parts.cend(), validPart))
            throw std::runtime_error("Use Data/<relative path> or Root/<relative path> for a physical projection");
        result[parts.first() + '/' + folded(parts.mid(1).join('/'))].append(raw);
    }
    return result;
}

QJsonObject details(const Projection& profile, const QString& key, const QString& relative,
                    const QJsonArray& providers, bool vfs) {
    const bool root = key.startsWith("Root/");
    QJsonObject result{{"namespace", key.left(4)}, {"path", root ? relative.mid(5) : relative},
                       {"providers", providers}};
    if (vfs) {
        // MO2 places the winner first, followed by alternatives from low to high.
        QJsonArray origins;
        for (qsizetype i = 0; i < providers.size(); ++i) {
            const auto provider = providers.at(i == 0 ? 0 : providers.size() - i).toObject();
            origins.append(provider.value("kind") == "data" ?
                profile.registered.value(key.mid(5), "data") : provider.value("name").toString());
        }
        result.insert("expectedOrigins", origins);
    }
    return result;
}

QJsonObject summary(const PhysicalIndex& index, const Projection& profile, const Selection& selected, bool vfs) {
    struct Match { QString winner; QJsonArray providers; };
    QHash<QString, Match> matches;
    QHash<QString, bool> seen;
    qsizetype data = 0, modRoot = 0, overwriteRoot = 0, contested = 0;
    for (qsizetype priority = 0; priority < profile.layers.size(); ++priority) {
        const auto& layer = index.sources.at(profile.layers.at(priority));
        for (const auto& file : layer.files) {
            const auto it = seen.find(file.key);
            if (it == seen.end()) {
                seen.insert(file.key, false);
                if (file.key.startsWith("Data/")) ++data;
                else if (layer.kind == "overwrite") ++overwriteRoot;
                else ++modRoot;
            } else if (!*it) {
                *it = true;
                ++contested;
            }
            if (selected.contains(file.key)) {
                auto& match = matches[file.key];
                if (match.providers.isEmpty()) match.winner = file.relative;
                match.providers.append(layer.provider(file, priority));
            }
        }
    }
    QJsonObject files;
    for (auto it = selected.cbegin(); it != selected.cend(); ++it) {
        const auto match = matches.constFind(it.key());
        QJsonValue value = QJsonValue::Null;
        if (match != matches.cend()) value = details(profile, it.key(), match->winner, match->providers, vfs);
        for (const auto& alias : it.value()) files.insert(alias, value);
    }
    auto result = index.coverage(&profile);
    result.insert("profile", profile.name);
    result.insert("layers", qint64(profile.layers.size()));
    result.insert("selected", files);
    result.insert("data", qint64(data));
    result.insert("contested", qint64(contested));
    result.insert("paths", qint64(seen.size()));
    if (!vfs) {
        result.insert("modRoot", qint64(modRoot));
        result.insert("overwriteRoot", qint64(overwriteRoot));
    }
    return result;
}
}

QJsonObject projectReport(const QJsonObject& saved, const QJsonObject& request) {
    const auto view = request.contains("view") ? request.value("view").toString() : QString("physical");
    if (view != "physical" && view != "vfs") throw std::runtime_error("Expected physical or vfs view");
    const bool vfs = view == "vfs";
    const auto selected = wanted(request.value("paths"), vfs);
    const PhysicalIndex index(saved, vfs);
    QJsonArray profiles;
    for (const auto& profile : index.profiles) profiles.append(summary(index, profile, selected, vfs));
    index.recheck();
    auto result = index.coverage();
    result.insert("schema", "mo2-bridge/project/1");
    result.insert("source", "inferred");
    result.insert("view", view);
    result.insert("atomic", false);
    result.insert("archiveMembers", "not-inspected");
    result.insert("profiles", profiles);
    result.insert("sources", qint64(index.sources.size()));
    result.insert("physicalFiles", qint64(index.physicalFiles()));
    return result;
}
}
