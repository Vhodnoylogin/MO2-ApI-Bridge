#include "mod_observation.h"
#include "organizer_lists.h"
#include "provenance.h"
#include "text.h"
#include "local_input.h"
#include <imodinterface.h>
#include <imodlist.h>
#include <imoinfo.h>
#include <iplugingame.h>
#include <QDir>
#include <QJsonDocument>
#include <QFileInfo>
#include <windows.h>

namespace bridge::inventory {
namespace {
QString canonical(const QString& path) {
    const auto real = QFileInfo(path).canonicalFilePath();
    return QDir::toNativeSeparators(real.isEmpty() ? QDir::cleanPath(path) : real);
}

QJsonValue loose(const research::LocalFolder& root, const QString& path) {
    if (!root.exists()) return QJsonValue::Null;
    auto folder = root;
    const auto parts = path.split('/');
    for (qsizetype i = 0; i + 1 < parts.size(); ++i) {
        folder = folder.child(parts.at(i));
        if (!folder.exists()) return false;
    }
    const auto file = "\\\\?\\" + research::childPath(folder.path(), parts.last());
    const auto attributes = GetFileAttributesW(reinterpret_cast<LPCWSTR>(file.utf16()));
    if (attributes == INVALID_FILE_ATTRIBUTES)
        return GetLastError() == ERROR_FILE_NOT_FOUND ? QJsonValue(false) : QJsonValue(QJsonValue::Null);
    if (attributes & FILE_ATTRIBUTE_REPARSE_POINT) return QJsonValue::Null;
    return !(attributes & (FILE_ATTRIBUTE_DEVICE | FILE_ATTRIBUTE_DIRECTORY));
}

QString endorsed(MOBase::EndorsedState state) {
    using enum MOBase::EndorsedState;
    switch (state) {
        case ENDORSED_FALSE: return "EndorsedState.ENDORSED_FALSE";
        case ENDORSED_TRUE: return "EndorsedState.ENDORSED_TRUE";
        case ENDORSED_UNKNOWN: return "EndorsedState.ENDORSED_UNKNOWN";
        case ENDORSED_NEVER: return "EndorsedState.ENDORSED_NEVER";
    }
    return {};
}

QString tracked(MOBase::TrackedState state) {
    using enum MOBase::TrackedState;
    switch (state) {
        case TRACKED_FALSE: return "TrackedState.TRACKED_FALSE";
        case TRACKED_TRUE: return "TrackedState.TRACKED_TRUE";
        case TRACKED_UNKNOWN: return "TrackedState.TRACKED_UNKNOWN";
    }
    return {};
}
}

QString orderDigest(const QJsonArray& rows) {
    const auto json = QJsonDocument(rows).toJson(QJsonDocument::Compact);
    QByteArray formatted;
    formatted.reserve(json.size());
    bool quoted = false, escaped = false;
    for (const char c : json) {
        formatted += c;
        if (escaped) escaped = false;
        else if (quoted && c == '\\') escaped = true;
        else if (c == '"') quoted = !quoted;
        else if (!quoted && c == ',') formatted += ' ';
    }
    return research::sha256(formatted);
}

QString modName(const QJsonObject& args, const Catalog& messages) {
    const auto name = args.value("name").toString();
    if (name.trimmed().isEmpty()) throw std::invalid_argument(messages("err.needName").toStdString());
    return name;
}

QString nexusDomain(MOBase::IOrganizer& host, const QString& requested, const QJsonObject& config) {
    const auto key = research::folded(requested.trimmed());
    const auto domains = config.value("nexusDomains").toObject();
    for (auto it = domains.begin(); it != domains.end(); ++it)
        if (research::folded(it.key()) == key && !it.value().toString().isEmpty())
            return it.value().toString().trimmed();
    const auto* game = host.managedGame();
    if (game && (key.isEmpty() || key == research::folded(game->gameShortName().trimmed()))) {
        const auto domain = game->gameNexusName();
        if (!domain.isEmpty()) return domain.trimmed();
    }
    return config.value("nexusDomainDefault").toString().trimmed();
}

QJsonObject target(MOBase::IOrganizer& host, const QString& name, const MOBase::IModInterface* mod) {
    const auto state = host.modList()->state(name);
    return {{"path", mod->absolutePath()}, {"active", state.testFlag(MOBase::IModList::STATE_ACTIVE)},
            {"essential", state.testFlag(MOBase::IModList::STATE_ESSENTIAL)}, {"priority", host.modList()->priority(name)},
            {"installationFile", mod->installationFile()}, {"version", mod->version().displayString()},
            {"nexusId", mod->nexusId()}, {"gameName", mod->gameName()}};
}

QJsonObject identity(MOBase::IOrganizer& host, const QString& instance, const QString& boot, const QString& name,
                     bool order, bool exact, const Catalog& messages) {
    const auto* mod = exact ? requireMod(host, name, messages) : host.modList()->getMod(name);
    QJsonObject row{{"serverBootId", boot}, {"instanceId", instance}, {"profile", host.profileName()},
                    {"profilePath", canonical(host.profilePath())}, {"modsPath", canonical(host.modsPath())},
                    {"mod", name}, {"target", mod ? QJsonValue(target(host, name, mod)) : QJsonValue(QJsonValue::Null)}};
    if (order) {
        const auto entries = mods(*host.modList(), true);
        row.insert("modCount", entries.size());
        row.insert("modOrderSha256", orderDigest(entries));
    }
    return row;
}

QJsonObject evidence(const QJsonObject& observations) {
    QString state = observations.isEmpty() ? "unknown" : "no-observed-divergence";
    QJsonObject seen;
    for (const auto& value : observations) {
        if (value.isNull()) state = "unknown";
        const auto row = value.toObject();
        for (auto i = row.begin(); i != row.end(); ++i) {
            if (seen.contains(i.key()) && seen.value(i.key()) != i.value()) {
                state = "diverged";
                break;
            }
            seen.insert(i.key(), i.value());
        }
        if (state == "diverged") break;
    }
    return {{"state", state}, {"observations", observations}, {"nativeAtomic", false}, {"diskAtomic", false},
            {"externalWritersTracked", false}, {"unobservedIntermediateChangesPossible", true}};
}

QJsonObject basicCard(MOBase::IOrganizer& host, const QString& name, const MOBase::IModInterface* mod,
                      const QJsonObject& current, const QJsonObject& config) {
    const int id = current.value("nexusId").toInt();
    const auto domain = id > 0 ? nexusDomain(host, current.value("gameName").toString(), config) : QString{};
    QJsonObject fields{{"mod", name}, {"nexusId", id}, {"categories", QJsonArray::fromStringList(mod->categories())},
                       {"url", domain.isEmpty() ? "" : QString("https://www.nexusmods.com/%1/mods/%2").arg(domain).arg(id)}};
    for (const auto* key : {"path", "active", "priority", "installationFile", "gameName", "version"})
        fields.insert(key, current.value(key));
    return fields;
}

Card card(MOBase::IOrganizer& host, const QString& instance, const QString& boot, const QString& name,
          bool order, const Catalog& messages, const QJsonObject& config) {
    const auto* mod = requireMod(host, name, messages, false);
    const auto before = identity(host, instance, boot, name, false, false, messages);
    const auto current = before.value("target").toObject();
    Card result{basicCard(host, name, mod, current, config), current, {}, true};
    auto& row = result.fields;
    row.insert("essential", current.value("essential"));
    row.insert("displayName", host.modList()->displayName(name));
    row.insert("isSeparator", mod->isSeparator());
    row.insert("isForeign", mod->isForeign());
    row.insert("isBackup", mod->isBackup());
    row.insert("isOverwrite", mod->isOverwrite());
    row.insert("urlFromMO2", mod->url());
    if (row.value("url").toString().isEmpty()) row.insert("url", mod->url());
    row.insert("newestVersion", mod->newestVersion().displayString());
    row.insert("ignoredVersion", mod->ignoredVersion().displayString());
    row.insert("primaryCategory", mod->primaryCategory());
    row.insert("notes", mod->notes());
    row.insert("comments", mod->comments());
    row.insert("endorsed", endorsed(mod->endorsedState()));
    row.insert("tracked", tracked(mod->trackedState()));
    try { result.provenance = mod->pluginSetting("mo2aibridge", "installProvenance", "null"); }
    catch (...) { result.available = false; }
    const auto after = identity(host, instance, boot, name, order, false, messages);
    row.insert("snapshot", evidence({{"before", before}, {"after", after}}));
    return result;
}

QJsonObject Card::read(int limit) const { return metadata::attach(fields, provenance, available, target, limit); }

QJsonObject looseFiles(const QString& directory, const QStringList& paths) {
    QJsonObject files;
    try {
        const research::LocalFolder root(research::localPath(directory));
        for (const auto& path : paths) {
            if (files.contains(path)) continue;
            try { files.insert(path, loose(root, path)); }
            catch (const std::exception&) { files.insert(path, QJsonValue::Null); }
        }
    } catch (const std::exception&) {}
    return files;
}

QJsonObject pathReport(const QString& mod, const QStringList& paths, const QJsonObject& before, const QJsonObject& after,
                       const QJsonObject& files, const QJsonObject& providers) {
    const bool unchanged = before == after;
    QJsonArray rows;
    bool complete = unchanged;
    for (const auto& path : paths) {
        const auto value = providers.value(path);
        const auto origins = unchanged && value.isArray() ? value : QJsonValue(QJsonValue::Null);
        const auto member = unchanged && files.value(path).isBool() ? files.value(path) : QJsonValue(QJsonValue::Null);
        const bool known = origins.isArray() && member.isBool();
        complete &= known;
        const auto names = origins.toArray();
        rows.append(QJsonObject{{"path", path}, {"looseMember", member}, {"origins", origins},
            {"status", !unchanged ? "snapshot-diverged" : known ? "ok" : "unknown"},
            {"provider", origins.isArray() ? QJsonValue(names.contains(mod)) : QJsonValue(QJsonValue::Null)},
            {"winner", names.isEmpty() ? QJsonValue(QJsonValue::Null) : names.first()}});
    }
    return {{"mod", mod}, {"snapshot", evidence({{"before", before}, {"after", after}})}, {"complete", complete},
            {"count", paths.size()}, {"files", rows}};
}
}
