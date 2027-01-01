#include "organizer_lists.h"
#include "plugin_graph.h"
#include "text.h"
#include <imodinterface.h>
#include <imodlist.h>
#include <imoinfo.h>
#include <ipluginlist.h>
#include <game_features/gameplugins.h>
#include <game_features/igamefeatures.h>
#include <algorithm>
#include <stdexcept>

namespace bridge::inventory {
const Fields modFields{"mod", "active", "priority", "essential", "version"};
const Fields pluginFields{"plugin", "active", "priority", "masters", "origin", "empty", "loadOrder",
    "master", "esl", "extension", "mo2MasterFlagged", "mo2LightFlagged", "mo2OrderGroup", "mo2LightEligible"};

namespace {
[[noreturn]] void missing(const QString& name, bool mod, const Catalog& catalog) {
    const auto why = mod ? catalog("err.noSuchMod", {{"mod", name}}) : catalog("err.noSuchPlugin", {{"name", name}});
    throw std::invalid_argument(why.toStdString());
}
QStringList select(const QStringList& visible, const Fields& names, bool mod, const Catalog& catalog) {
    if (names.isEmpty()) return visible;
    QStringList selected;
    auto missingNames = names;
    for (const auto& name : visible)
        if (names.contains(name)) {
            selected.append(name);
            missingNames.remove(name);
        }
    if (!missingNames.isEmpty())
        missing(*std::min_element(missingNames.cbegin(), missingNames.cend(), unicodeLess), mod, catalog);
    return selected;
}

QJsonObject direct(MOBase::IOrganizer& host, const QString& name) {
    auto& list = *host.pluginList();
    QHash<QString, QString> names;
    for (const auto& value : list.pluginNames()) {
        const auto key = research::folded(value);
        if (names.contains(key)) throw std::invalid_argument("Ambiguous plugin identities");
        names.insert(key, value);
    }
    const auto plugin = names.value(research::folded(name));
    if (plugin.isEmpty()) throw std::invalid_argument("Unknown plugin");
    const auto mod = list.origin(plugin);
    QJsonArray result;
    QHash<QString, QString> cache{{research::folded(plugin), mod}};
    for (const auto& master : list.masters(plugin)) {
        const auto key = research::folded(master);
        if (!cache.contains(key) && names.contains(key)) cache.insert(key, list.origin(names.value(key)));
        result.append(QJsonObject{{"plugin", plugin}, {"mod", mod}, {"master", master},
            {"masterMod", cache.contains(key) ? QJsonValue(cache.value(key)) : QJsonValue(QJsonValue::Null)}});
    }
    return {{"profile", host.profileName()}, {"edges", result}};
}
}

MOBase::IModInterface* requireMod(MOBase::IOrganizer& host, const QString& name, const Catalog& catalog, bool exact) {
    auto* mod = host.modList()->getMod(name);
    if (!mod || (exact && (name.isEmpty() || mod->name() != name))) missing(name, true, catalog);
    return mod;
}
bool active(MOBase::IPluginList& plugins, const QString& name) {
    const auto state = plugins.state(name);
    if (state == MOBase::IPluginList::STATE_MISSING) throw std::runtime_error("Plugin state unavailable");
    return state.testFlag(MOBase::IPluginList::STATE_ACTIVE);
}

QJsonArray pluginOrder(MOBase::IPluginList& list) {
    auto names = list.pluginNames();
    std::sort(names.begin(), names.end(), unicodeLess);
    QJsonArray rows;
    for (const auto& name : std::as_const(names))
        rows.append(QJsonArray{name, active(list, name), list.priority(name), list.loadOrder(name)});
    return rows;
}

QJsonArray mods(MOBase::IModList& list, bool compact, const Fields& fields, const Fields& names, const Catalog& messages) {
    QJsonArray rows;
    const bool flags = compact || fields.contains("active") || fields.contains("essential");
    for (const auto& name : select(list.allModsByProfilePriority(), names, true, messages)) {
        QJsonObject row{{"mod", name}};
        if (flags) {
            const auto state = list.state(name);
            const bool enabled = state.testFlag(MOBase::IModList::STATE_ACTIVE);
            const bool essential = state.testFlag(MOBase::IModList::STATE_ESSENTIAL);
            if (compact) {
                rows.append(QJsonArray{name, enabled, essential, list.priority(name)});
                continue;
            }
            if (fields.contains("active")) row.insert("active", enabled);
            if (fields.contains("essential")) row.insert("essential", essential);
        }
        if (fields.contains("priority")) row.insert("priority", list.priority(name));
        if (fields.contains("version")) {
            QJsonValue version = QJsonValue::Null;
            try { if (const auto* mod = list.getMod(name)) version = mod->version().displayString(); }
            catch (...) {}
            row.insert("version", version);
        }
        rows.append(row);
    }
    return rows;
}

QJsonArray plugins(MOBase::IOrganizer& host, const Fields& fields, const Fields& names, const Catalog& messages) {
    auto& list = *host.pluginList();
    const auto selected = select(list.pluginNames(), names, false, messages);
    QJsonValue lightSupported = QJsonValue::Null;
    if (fields.contains("mo2LightEligible")) {
        if (const auto* features = host.gameFeatures())
            if (const auto game = features->gameFeature<MOBase::GamePlugins>())
                lightSupported = game->lightPluginsAreSupported();
    }
    const bool group = fields.contains("mo2OrderGroup");
    const bool wantMaster = fields.contains("master") || group;
    const bool wantLight = fields.contains("esl") || fields.contains("mo2LightEligible");
    const bool masterFlag = wantMaster || fields.contains("mo2MasterFlagged");
    const bool lightFlag = wantLight || fields.contains("mo2LightFlagged");
    QList<QJsonObject> entries;
    entries.reserve(selected.size());
    for (const auto& name : selected) {
        QJsonObject row{{"plugin", name}};
        if (fields.contains("active")) row.insert("active", active(list, name));
        if (fields.contains("priority")) row.insert("priority", list.priority(name));
        if (fields.contains("origin")) row.insert("origin", list.origin(name));
        if (fields.contains("masters")) row.insert("masters", QJsonArray::fromStringList(list.masters(name)));
        if (fields.contains("loadOrder")) row.insert("loadOrder", list.loadOrder(name));
        if (fields.contains("empty")) row.insert("empty", list.hasNoRecords(name));
        if (fields.contains("extension")) {
            const auto dot = name.lastIndexOf('.');
            row.insert("extension", dot > 0 ? name.mid(dot).toLower() : QString{});
        }
        const bool master = masterFlag && list.isMasterFlagged(name), light = lightFlag && list.isLightFlagged(name);
        const bool isMaster = master || (wantMaster && list.hasMasterExtension(name));
        const bool extension = (wantLight || group) && list.hasLightExtension(name);
        if (fields.contains("master")) row.insert("master", isMaster);
        if (fields.contains("esl")) row.insert("esl", light || extension);
        if (fields.contains("mo2MasterFlagged")) row.insert("mo2MasterFlagged", master);
        if (fields.contains("mo2LightFlagged")) row.insert("mo2LightFlagged", light);
        if (group) row.insert("mo2OrderGroup", isMaster || extension ? "master" : "regular");
        if (fields.contains("mo2LightEligible")) row.insert("mo2LightEligible", light || extension ? lightSupported : QJsonValue(false));
        entries.append(row);
    }
    if (fields.contains("loadOrder")) {
        auto rank = [](const auto& row) {
            const auto n = row.value("loadOrder").toInt();
            return n < 0 ? 1000000 : n;
        };
        std::stable_sort(entries.begin(), entries.end(), [&](const auto& a, const auto& b) { return rank(a) < rank(b); });
    }
    QJsonArray rows;
    for (const auto& row : std::as_const(entries)) rows.append(row);
    return rows;
}

QJsonObject origins(MOBase::IOrganizer& host, const QString& path) {
    QJsonObject result{{"path", path}, {"origins", QJsonValue::Null}, {"winner", QJsonValue::Null}};
    try {
        const auto names = host.getFileOrigins(path);
        result.insert("origins", QJsonArray::fromStringList(names));
        result.insert("status", names.isEmpty() ? "not-found" : "found");
        if (!names.isEmpty()) result.insert("winner", names.first());
    } catch (...) { result.insert("status", "native-unavailable"); }
    return result;
}

QJsonObject list(MOBase::IOrganizer& host, const QString& path, const QJsonObject& args, const Catalog& messages) {
    const bool mod = path == "/mods";
    const auto& allowed = mod ? modFields : pluginFields;
    Fields fields = allowed, names;
    if (mod) fields.remove("version");
    if (args.contains("name")) {
        const auto name = args.value("name");
        const auto array = name.isArray() ? name.toArray() : QJsonArray{name};
        for (const auto& value : array) names.insert(value.toString());
        if (names.isEmpty() || names.contains("")) throw std::invalid_argument(messages("err.needName").toStdString());
    }
    if (args.contains("fields")) {
        fields.clear();
        for (const auto& item : args.value("fields").toString().split(',')) {
            const auto key = item.trimmed();
            if (!allowed.contains(key)) throw std::invalid_argument(mod ? "Unknown mod field" : "Unknown plugin field");
            fields.insert(key);
        }
    }
    const auto rows = mod ? mods(*host.modList(), false, fields, names, messages) : plugins(host, fields, names, messages);
    return {{"count", rows.size()}, {mod ? "mods" : "plugins", rows}};
}

QJsonObject links(MOBase::IOrganizer& host, const QJsonObject& args, const Catalog& messages, bool diagnostics) {
    QSet<QString> mods;
    if (!diagnostics && args.contains("mod") && !args.contains("plugin")) {
        const auto name = args.value("mod").toString();
        requireMod(host, name, messages);
        mods.insert(name);
    }
    if (!diagnostics && args.value("direction") == "masters" && !args.contains("mod") &&
        !args.value("plugin").toString().isEmpty()) return direct(host, args.value("plugin").toString());
    const auto rows = plugins(host, {"active", "origin", "masters", "loadOrder"});
    QJsonArray providers;
    if (!mods.isEmpty())
        for (const auto& value : rows) {
            const auto row = value.toObject();
            if (mods.contains(row.value("origin").toString())) providers.append(origins(host, row.value("plugin").toString()));
        }
    return graph(host.profileName(), rows, args, providers, diagnostics);
}

QJsonObject files(MOBase::IOrganizer& host, const QString& path, const QJsonObject& args, const Catalog& messages) {
    const auto rel = args.value("path").toString(path == "/vfs" ? "." : "");
    QJsonObject result{{"path", rel}};
    if (path == "/origins") result.insert("origins", QJsonArray::fromStringList(host.getFileOrigins(rel)));
    else if (path == "/resolve") {
        if (rel.isEmpty()) throw std::invalid_argument(messages("err.needPath").toStdString());
        result.insert("real", host.resolvePath(rel));
    } else {
        const auto kind = args.value("kind").toString("files");
        if (kind != "files" && kind != "dirs" && kind != "both") throw std::invalid_argument("Expected files, dirs or both");
        if (kind != "dirs") {
            const auto mask = args.value("filter").toString("*");
            result.insert("filter", mask);
            result.insert("files", QJsonArray::fromStringList(host.findFiles(rel, QStringList{mask})));
        }
        if (kind != "files") result.insert("dirs", QJsonArray::fromStringList(host.listDirectories(rel == "." ? "" : rel)));
    }
    return result;
}
}
