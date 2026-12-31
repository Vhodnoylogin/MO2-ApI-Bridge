#include "update_inputs.h"
#include "local_input.h"
#include "mod_observation.h"
#include "request_values.h"
#include "text.h"
#include <imodinterface.h>
#include <imodlist.h>
#include <imoinfo.h>
#include <iplugingame.h>
#include <QRegularExpression>
#include <algorithm>
#include <cmath>

namespace bridge::updates {
namespace {
int integer(const QJsonObject& args, const QString& key, int minimum, int fallback) {
    if (!args.contains(key)) return fallback;
    bool ok;
    const auto value = args.value(key).toString().toInt(&ok);
    if (!ok || value < minimum) input::invalid("Invalid update "+key);
    return value;
}
QString domain(const QString& name) {
    static const QRegularExpression valid(R"(\A[a-z0-9][a-z0-9_-]*\z)");
    const auto normalized = name.trimmed().toLower();
    return valid.match(normalized).hasMatch() ? normalized : QString{};
}
QJsonValue timestamp(qint64 seconds) {
    return seconds ? QJsonValue(seconds) : QJsonValue(QJsonValue::Null);
}
}

Snapshot capture(MOBase::IOrganizer& host, const QJsonObject& args, const QJsonObject& config, const Catalog& messages) {
    Snapshot result;
    const auto updates = config.value("updates").toObject();
    const auto scan = args.value("all").toString();
    result.all = !scan.isEmpty() && scan != "0" && scan != "false" && scan != "no";
    result.offset = integer(args,"offset",0,0);
    result.limit = integer(args,"limit",1,std::max(1,updates.value("maxPerCall").toInt(50)));
    const auto timeout = args.contains("timeout") ? args.value("timeout").toString().toDouble() :
        updates.value("timeoutSec").toDouble(30);
    if (!std::isfinite(timeout) || timeout <= 0 || timeout > INT_MAX/1000) input::invalid("Invalid update timeout");
    result.timeoutMs = std::max(1,int(std::ceil(timeout*1000)));
    QStringList requested;
    if (!result.all) {
        const auto names = args.value("mod");
        if (names.isString()) requested.append(names.toString());
        else for (const auto& name : names.toArray()) requested.append(name.toString());
        if (requested.isEmpty() || requested.contains(QString{})) input::invalid(messages("err.needModOrAll"));
    }
    const QSet<QString> wanted(requested.begin(),requested.end());
    const auto* game = host.managedGame();
    if (game) result.managed = research::folded(game->gameShortName().trimmed());
    const auto domains = config.value("nexusDomains").toObject();
    for (auto it = domains.begin(); it != domains.end(); ++it)
        result.aliases.insert(research::folded(it.key().trimmed()),domain(it.value().toString()));
    if (!result.managed.isEmpty())
        result.aliases.insert(result.managed,domain(inventory::nexusDomain(host,result.managed,config)));

    auto* list = host.modList();
    if (!list) input::invalid("Mod list unavailable");
    QSet<QString> seen;
    QHash<QString,Target> found;
    // Page neighbours outside the requested slice still contribute installation times.
    auto add = [&](const QString& name, bool listed) {
        if (seen.contains(name)) return;
        seen.insert(name);
        auto* mod = list->getMod(name);
        if (!mod) {
            Target missing{{{"mod",name},{"missing",true}},{}};
            if (result.all) result.targets.append(missing);
            else if (wanted.contains(name)) found.insert(name,missing);
            return;
        }
        const auto id = mod->nexusId();
        const auto archive = mod->installationFile();
        auto gameName = mod->gameName();
        if (gameName.isEmpty() && game) gameName = game->gameShortName();
        const auto key = research::folded(gameName.trimmed());
        if (id > 0 && !result.aliases.contains(key))
            result.aliases.insert(key,domain(inventory::nexusDomain(host,gameName,config)));
        const Page page{result.aliases.value(key),id};
        if (id > 0 && !page.first.isEmpty() && listed && !archive.isEmpty())
            result.pages[page].installations.append(archive);
        if (result.all) {
            if (mod->isSeparator()) return;
            ++result.total;
            if (result.total <= result.offset || result.targets.size() >= result.limit) return;
        } else if (!wanted.contains(name)) return;
        Target target{{{"mod",name},{"nexusId",id},{"game",gameName},{"installationFile",archive},
            {"version",mod->version().displayString()},{"mo2NewestVersion",mod->newestVersion().displayString()},
            {"ignoredVersion",mod->ignoredVersion().displayString()}},page};
        if (result.all) result.targets.append(target);
        else found.insert(name,target);
    };
    for (const auto& name : list->allModsByProfilePriority()) add(name,true);
    for (const auto& name : requested) {
        add(name,false);
        result.targets.append(found.value(name));
        if (!found.value(name).card.value("missing").toBool()) ++result.total;
    }
    QSet<Page> relevant;
    for (const auto& row : std::as_const(result.targets))
        if (row.page.second > 0 && !row.page.first.isEmpty()) relevant.insert(row.page);
    result.pages.removeIf([&](const auto& item) { return !relevant.contains(item.key()); });
    for (const auto& page : std::as_const(relevant))
        if (!result.pages.contains(page)) result.pages.insert(page,PageInputs{});
    if (!relevant.isEmpty()) result.root = host.downloadsPath();
    return result;
}

void Snapshot::index() {
    if (pages.isEmpty()) return;
    QHash<QString,qint64> modified;
    QSet<QString> unavailable;
    try {
        const research::LocalFolder downloads(research::localPath(root));
        const auto rows = downloads.entries();
        for (const auto& row : rows) {
            if (row.directory) continue;
            if (row.redirected || !research::validPart(row.name)) {
                unavailable.insert(research::folded(row.name));
                continue;
            }
            modified.insert(research::folded(row.name),row.modified/10000000-11644473600LL);
        }
        for (const auto& row : rows) {
            if (row.directory || !row.name.endsWith(".meta",Qt::CaseInsensitive)) continue;
            const auto archive = row.name.chopped(5);
            const auto key = research::folded(archive);
            if (!modified.contains(key) && !unavailable.contains(key)) continue;
            if (row.redirected) { ++issues; continue; }
            try {
                const auto data = research::readRequired(research::childPath(downloads.path(),row.name));
                QString game;
                int mod = 0;
                qint64 file = 0;
                for (auto line : data.split('\n')) {
                    line = line.trimmed();
                    if (line.startsWith("gameName=")) game = QString::fromUtf8(line.sliced(9)).trimmed();
                    if (line.startsWith("modID=")) mod = line.sliced(6).toInt();
                    if (line.startsWith("fileID=")) file = line.sliced(7).toLongLong();
                }
                const Page page{aliases.value(game.isEmpty() ? managed : research::folded(game)),mod};
                auto match = pages.find(page);
                if (match == pages.end()) continue;
                if (unavailable.contains(key)) { ++issues; continue; }
                match->downloaded.names.insert(archive);
                if (file > 0) match->downloaded.ids.insert(file);
                match->byName.insert(archive,std::max(qint64(0),file));
            } catch (const std::exception&) { ++issues; }
        }
    } catch (const std::exception&) { ++issues; }
    const auto time = [&](const QString& archive) {
        auto it = times.constFind(archive);
        if (it != times.cend()) return it.value();
        auto value = uploadTime(archive);
        if (!value) {
            const auto key = research::folded(archive);
            if (unavailable.contains(key)) ++issues;
            value = modified.value(key);
        }
        times.insert(archive,value);
        return value;
    };
    for (const auto& target : std::as_const(targets)) {
        auto it = pages.find(target.page);
        if (it != pages.end()) it->installations.append(target.card.value("installationFile").toString());
    }
    for (auto& page : pages) {
        for (const auto& name : std::as_const(page.installations)) page.installed = std::max(page.installed,time(name));
        page.disk = page.installed;
        for (const auto& name : std::as_const(page.downloaded.names)) page.disk = std::max(page.disk,time(name));
    }
}

QJsonObject Snapshot::verdict(const Target& target, const QJsonArray& files, const Catalog& messages, int count) const {
    const auto position = pages.constFind(target.page);
    if (position == pages.cend()) input::invalid("Missing update page");
    const auto& page = position.value();
    auto result = decide(files,page.downloaded,page.installed,count,page.disk);
    const auto args = result.take("whyArgs").toObject();
    QMap<QString,QString> params;
    for (auto it = args.begin(); it != args.end(); ++it) params.insert(it.key(),it.value().toString());
    result.insert("why",messages(result.value("why").toString(),params));
    const auto name = target.card.value("installationFile").toString();
    const auto current = times.value(name);
    result.insert("installed",QJsonObject{{"file",name},{"fileId",page.byName.value(name)},
        {"time",timestamp(current)},{"date",stamp(current)},{"pageTime",timestamp(page.installed)},{"pageDate",stamp(page.installed)}});
    result.insert("downloaded",QJsonArray::fromStringList(page.byName.keys()));
    result.insert("files",files.size());
    result.insert("checked",true);
    for (auto it = target.card.begin(); it != target.card.end(); ++it) result.insert(it.key(),it.value());
    return result;
}
}
