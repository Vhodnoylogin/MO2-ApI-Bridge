#include "mod_observation.h"
#include "organizer_lists.h"
#include "provenance.h"
#include "text.h"
#include <imodinterface.h>
#include <imodlist.h>
#include <imoinfo.h>
#include <iplugingame.h>
#include <QDir>
#include <QJsonDocument>
#include <QFileInfo>

namespace bridge::inventory {
namespace {
QString canonical(const QString& path) {
    const auto real = QFileInfo(path).canonicalFilePath();
    return QDir::toNativeSeparators(real.isEmpty() ? QDir::cleanPath(path) : real);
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
}
