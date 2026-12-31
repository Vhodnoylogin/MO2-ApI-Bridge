#include "mod_removal.h"
#include "mod_actions.h"
#include "mod_observation.h"
#include "remove_ui.h"
#include "request_values.h"
#include "order_documents.h"
#include "host_files.h"
#include "install_paths.h"
#include "text.h"
#include <QtConcurrent/QtConcurrentRun>
#include <imoinfo.h>
#include <imodlist.h>
#include <imodinterface.h>
#include <ipluginlist.h>
#include <QApplication>
#include <QFile>
#include <QDir>

namespace bridge::mods {
namespace {
using Host = MOBase::IOrganizer;
using Future = QFuture<QJsonObject>;
using input::invalid;
QJsonArray setup(Host& org, const QString& omit = {}) {
    auto& list = *org.modList();
    QJsonArray rows;
    for (const auto& name : list.allModsByProfilePriority()) {
        if (name == omit) continue;
        rows.append(QJsonArray{name, list.state(name).testFlag(MOBase::IModList::STATE_ACTIVE)});
    }
    return rows;
}
bool persisted(Host& org, const QString& root, const QJsonArray& rows, const QString& absent = {}) {
    const auto text = research::utf8(research::readRequired(research::childPath(root, "modlist.txt")));
    if (!text) return false;
    QSet<QString> wanted;
    QJsonArray expected;
    for (const auto& item : rows) {
        const auto name = item.toArray().first().toString();
        const auto* mod = org.modList()->getMod(name);
        if (!mod) return false;
        if (mod->isForeign()) continue;
        wanted.insert(name);
        expected.append(item);
    }
    auto count = expected.size();
    for (const auto& line : QString(*text).replace('\r', '\n').split('\n', Qt::SkipEmptyParts)) {
        if (!line.startsWith('+') && !line.startsWith('-') && !line.startsWith('*')) continue;
        const auto name = line.mid(1);
        if (name == absent) return false;
        if (!wanted.contains(name)) continue;
        if (!count || line.startsWith('*') || expected.at(--count) != QJsonArray{name, line.startsWith('+')})
            return false;
    }
    return count == 0;
}
QJsonObject choices(const QJsonObject& snapshot) {
    return {{"order", snapshot.value("order")},{"states", snapshot.value("states")}};
}
bool preserved(const QJsonObject& original, const QJsonObject& now, const QStringList& keep) {
    const auto names = now.value("order").toArray();
    const auto before = original.value("states").toObject();
    const auto after = now.value("states").toObject();
    const QSet<QString> retained(keep.cbegin(), keep.cend());
    QStringList still;
    for (const auto& value : names) {
        const auto name = value.toString();
        if (!before.contains(name)) return false;
        if (retained.contains(name)) {
            if (after.value(name) != before.value(name)) return false;
            still.append(name);
        }
    }
    return still == keep;
}
struct Observation {
    inventory::Card card;
    QString downloads;
    Observation(Host& org, const QString& mod, const Catalog& messages, const QJsonObject& config)
        : card(inventory::card(org, {}, {}, mod, false, messages, config)), downloads(org.downloadsPath()) {
        if (!org.modList()->getMod(mod) || org.modList()->getMod(mod)->name() != mod) invalid(messages("err.needMod"));
        QJsonObject summary = inventory::basicCard(org, mod, org.modList()->getMod(mod), card.target, config);
        summary.insert("notes", card.fields.value("comments"));
        summary.insert("installProvenanceSettingAvailable", card.available);
        QJsonValue raw(QJsonValue::Null);
        if (!card.provenance.isNull()) {
            if (card.provenance.typeId() == QMetaType::QString) raw = card.provenance.toString();
            else if (card.provenance.typeId() == QMetaType::QByteArray)
                raw = QJsonObject{{"nativeType","QByteArray"},{"encoding","base64"},
                                  {"data",QString::fromLatin1(card.provenance.toByteArray().toBase64())}};
            else invalid(messages("err.receiptEncoding"));
        }
        summary.insert("installProvenanceRaw",raw);
        card.fields = summary;
    }
    QJsonObject inspect(int limit) const {
        auto result = card.read(limit);
        const auto paths = disk::inventory(result.value("path").toString(), {}, limit, true);
        result.insert("files",paths.failures ? -1 : paths.files.size());
        if (paths.failures) result.insert("inventoryErrors", paths.diagnostics());
        const auto file = result.value("installationFile").toString();
        QString path;
        if (!file.isEmpty()) {
            try {
                const auto root = research::localPath(downloads);
                const auto candidate = research::validPart(file) ? research::childPath(root, file)
                                                                 : QDir::toNativeSeparators(file);
                if (install::inDownloads(candidate,downloads)) path = candidate;
            } catch (...) {}
        }
        result.insert("archivePath",path);
        result.insert("archiveOnDisk",!path.isEmpty());
        return result;
    }
};

// The retained archive is a possible reinstall source. It is not a backup of
// local edits or an instruction to reproduce an obsolete mod selection.
struct Removal {
    Host& org;
    QMainWindow* window;
    HostSignals& hooks;
    Change change;
    QJsonObject config;
    QString name, root, phase, downloadRoot;
    TargetFolder target;
    QJsonObject plugins, out;
    QJsonArray before, after;
    QStringList keep;
    bool started = false;
    std::optional<research::FileStamp> archive;
    int timeout = 0;

    Removal(Host& h, QMainWindow* w, HostSignals& signals_, const Change& c, const QJsonObject& settings,
            const QString& mod)
        : org(h), window(w), hooks(signals_), change(c), config(settings), name(mod),
          root(research::localPath(h.profilePath())), downloadRoot(h.downloadsPath()), target(TargetFolder::identify(org, mod)),
          plugins(choices(order::preservation(org))), before(setup(h)), after(setup(h,mod)),
          timeout(settings.value("timeouts").toObject().value("modRemoveRefresh").toInt(30)) {
        for (const auto& value : plugins.value("order").toArray())
            if (org.pluginList()->origin(value.toString()) != mod) keep.append(value.toString());
    }
    void stage(const QString& value) { phase = value; change.record->stage("remove-" + value); }
    void require(bool ok, const QString& key = "err.removeState") const {
        if (!ok) invalid(change.messages(key, {{"mod",name}}));
    }
    void available(bool confirm = false) const {
        change.requireProfile(org.profileName());
        require(research::localPath(org.profilePath()) == root);
        const auto ping = pingHost(org, window, hooks);
        require(ping.value("ok") == true && ping.value("busyKnown") == true);
        if (!ping.value("busy").isNull()) {
            const auto busy = ping.value("busy").toObject();
            require(confirm && busy.value("windowLocked") == true && busy.value("app").isNull() &&
                    busy.value("pids") == QJsonArray{} && busy.value("mo2Run") == QJsonArray{} &&
                    busy.value("viaMO2") == false && busy.value("heldByUnknown") == true && busy.value("isGame") == false);
        }
        require((confirm || !QApplication::activeModalWidget()) && !QApplication::activePopupWidget());
    }
    void check(bool confirm = false) const {
        available(confirm);
        target.verify(org);
        const auto current = order::preservation(org);
        require(setup(org) == before && choices(current) == plugins && RefreshClock::idle(org));
        require(current.value("persisted") == true && persisted(org, root, before), "err.removePending");
    }
    QJsonObject error(const std::exception& e) {
        out.insert("applied",false);
        out.insert("failed",true);
        out.insert("partial",started);
        out.insert("preservationStarted",started);
        out.insert("reason","removal");
        out.insert("phase",phase);
        out.insert("error",QString::fromUtf8(e.what()));
        out.insert("reconciliationRequired",true);
        return out;
    }

    Future prepare(const QJsonObject& card, bool recycle, QObject* owner) {
        out = {{"applied",false},{"mod",name},{"path",target.path},{"card",card},
               {"archiveKept",true},{"archiveRecycled",false},{"removalComplete",false},
               {"setupBefore",QJsonObject{{"profile",root},{"mods",before}}},{"pluginsBefore",plugins},
               {"undo",QJsonValue::Null},{"reversal",install::reversal(card,true)}};
        stage("preserve");
        require(!card.contains("inventoryErrors"),"err.removeState");
        const auto arc = card.value("archivePath").toString();
        if (recycle && !card.value("installationFile").toString().isEmpty()) {
            require(install::inDownloads(arc,downloadRoot), "err.removeArchive");
            archive = files::stamp(arc);
        }
        check();
        require(hooks.refresh.available() && timeout > 0, "err.removeRefresh");
        order::Document(research::childPath(root,"modlist.txt")).replaceable();
        started = true;
        return hooks.refresh.begin(org,owner,timeout).then(owner, [](QString state) {
            return QJsonObject{{"refresh",state}};
        });
    }
    Future remove(const QJsonObject& sync, QObject* owner) {
        require(sync.value("refresh") == "observed","err.removeRefresh");
        stage("native-remove");
        check();
        const auto receipt = nativeRemove(org, window, target, config, [&] { check(true); });
        out.insert("nativeRemoval",receipt);
        if (receipt.contains("error")) invalid(change.messages("err.nativeRemove", {{"reason",receipt.value("error").toString()}}));
        stage("refresh");
        available();
        return hooks.refresh.begin(org,owner,timeout).then(owner, [](QString state) {
            return QJsonObject{{"refresh",state}};
        });
    }
    QJsonObject finish(const QJsonObject& sync) {
        require(sync.value("refresh") == "observed","err.removeRefresh");
        stage("readback");
        available();
        const auto now = setup(org);
        const auto snapshot = order::preservation(org);
        bool missing = true;
        const auto modsRoot = research::localPath(org.modsPath());
        require(research::childPath(modsRoot,name) == target.path);
        for (const auto& item : research::children(modsRoot))
            if (item.name.compare(name,Qt::CaseInsensitive) == 0) missing = false;
        const QJsonObject checks{{"modelRemoved",org.modList()->getMod(name) == nullptr},
                                 {"filesystemRemoved",missing},{"otherModsPreserved",now == after},
                                 {"profilePersisted",now == after && persisted(org,root,after,name)},
                                 {"pluginsPersisted",snapshot.value("persisted")},
                                 {"otherPluginsPreserved",preserved(plugins,snapshot,keep)}};
        for (auto it=checks.begin(); it!=checks.end(); ++it) out.insert(it.key(),it.value());
        for (const auto& ok : checks) require(ok == true,"err.removeFailed");
        out.insert("removalComplete",true);
        if (archive) {
            stage("archive");
            const auto card = out.value("card").toObject();
            const auto arc = card.value("archivePath").toString();
            const research::LocalFolder directory(research::localPath(downloadRoot));
            available();
            require(org.downloadsPath() == downloadRoot && install::inDownloads(arc, downloadRoot) &&
                    *archive == directory.stamp(arc.section('\\',-1)), "err.removeArchive");
            // No permanent-delete fallback for a missing or unavailable Recycle Bin.
            require(QFile::moveToTrash(arc) && !QFile::exists(arc), "err.removeArchive");
            out.insert("archiveKept",false);
            out.insert("archiveRecycled",true);
            out.insert("reversal",install::reversal(card,false));
        }
        out.insert("applied",true);
        out.insert("undo",out.value("reversal").toObject().value("nativeReinstall"));
        return out;
    }
};
}

Future removalPreview(Host& org, const QJsonObject& args, const Catalog& messages, const QJsonObject& config,
                      const QJsonValue& busy) {
    if (args.contains("active") || args.contains("mods") || args.contains("expectedStates"))
        invalid("Removal requires one mod and no active state");
    const auto name = folderName(args.value("mod").toString(),messages);
    const bool recycle = input::flag(args,"withArchive",messages);
    const int limit = config.value("listLimit").toInt(200);
    QJsonObject query{{"mod",name},{"active",false}};
    if (args.contains("paths")) query.insert("paths",args.value("paths"));
    auto result = preview(org,query,messages,busy,limit);
    result.insert("changedTargets",QJsonArray{name});
    result.insert("blocked",refusal(busy,"op.remove",messages));
    result.insert("pluginsSaved",order::preservation(org).value("persisted"));
    result.insert("modlistSaved",persisted(org,research::localPath(org.profilePath()), setup(org)));
    const Observation sample(org,name,messages,config);
    return QtConcurrent::run([sample, result, limit, recycle]() mutable {
        const auto info = sample.inspect(limit);
        result.insert("card",info);
        result.insert("reversal",install::reversal(info,!recycle));
        return result;
    });
}

Future remove(Host& org, QMainWindow* window, HostSignals& hooks, const Change& change, const QJsonObject& config,
              QObject* owner) {
    const auto name = folderName(change.args.value("mod").toString(),change.messages);
    const auto recycle = input::flag(change.args,"withArchive",change.messages);
    const Observation sample(org,name,change.messages,config);
    const auto limit = config.value("listLimit").toInt(200);
    auto card = QtConcurrent::run([sample,limit] { return sample.inspect(limit); });
    if (auto danger = change.danger(); !danger.isEmpty()) {
        return card.then([danger,name,recycle](const QJsonObject& info) mutable {
            danger.insert("mod",name);
            danger.insert("withArchive",recycle);
            danger.insert("card",info);
            danger.insert("reversal",install::reversal(info,true));
            return danger;
        });
    }
    const auto cycle = std::make_shared<Removal>(org,window,hooks,change,config,name);
    auto work = card.then(owner, [cycle,owner,recycle](const QJsonObject& info) {
        return cycle->prepare(info,recycle,owner);
    }).unwrap().then(owner, [cycle,owner](const QJsonObject& sync) {
        return cycle->remove(sync,owner);
    }).unwrap().then(owner, [cycle](const QJsonObject& sync) {
        return cycle->finish(sync);
    });
    return work.then(owner, [cycle](Future finished) {
        try { return finished.result(); }
        catch (const std::exception& e) { return cycle->error(e); }
    });
}
}
