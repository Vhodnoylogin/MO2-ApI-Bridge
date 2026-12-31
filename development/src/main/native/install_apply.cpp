#include "installation.h"
#include "installer_channel.h"
#include "install_paths.h"
#include "json_wire.h"
#include "provenance.h"
#include "request_values.h"
#include <imodinterface.h>
#include <imodlist.h>
#include <imoinfo.h>
#include <QSettings>
#include <QPromise>
#include <QTimer>
#include <QtConcurrent/QtConcurrentRun>

namespace bridge::install {
namespace {
void require(bool ok, const QString& reason) {
    if (!ok) throw Refusal(reason);
}

Target preflight(const Manager& manager, const Change& change, const Input& input) {
    const auto target = manager.target(input.name,true,&change);
    if (!inDownloads(input.path,target.identity.value("downloadsPath").toString()))
        input::invalid(change.messages("err.nativeDownloads"));
    if (target.exists || !target.identity.value("target").isNull())
        input::invalid(change.messages("err.nativeNewOnly"));
    manager.companion({{"action","check"}});
    return target;
}

QVariantMap sourceSettings(const QString& archive, bool optional) {
    const auto file = archive + ".meta";
    const disk::ReadLock pin(file);
    if (pin.missing()) {
        require(optional,"download-accounting");
        return {};
    }
    QSettings download(file,QSettings::IniFormat);
    download.setFallbacksEnabled(false);
    QVariantMap current;
    for (auto& key : download.allKeys()) current.insert(key,download.value(key));
    require(download.status() == QSettings::NoError,"download-metadata-unreadable");
    return current;
}

struct Verified {
    std::optional<Payload> files;
    bool archive = false;
    QString failure;
};
Verified observed(const Archive& source, const QString& target, int limit) {
    Verified result;
    try {
        result.files = payload(target,source.evidence.value("files").toArray(),limit);
        source.verify();
        result.archive = research::verifiedDigest(source.path,source.stamp,QDeadlineTimer(QDeadlineTimer::Forever)) == source.digest;
    } catch (...) { result.failure = result.files ? "archive-changed" : "payload-unavailable"; }
    return result;
}

// installMod starts its own asynchronous directory refresh. Before persisting
// any further data, let MO2 finish handling the refresh and re-enable its
// controls. A callback can fire synchronously, even when registration returns
// false. Observe it only once and continue on a subsequent organizer turn.
struct InstallationRefresh : std::enable_shared_from_this<InstallationRefresh> {
    QPromise<bool> promise;
    QDeadlineTimer deadline{30000};
    std::atomic_bool signalled = false;

    void observe(QObject* context, QPointer<QMainWindow> window) {
        if (promise.isCanceled()) return;
        if (signalled.load() && window && window->isEnabled()) promise.addResult(true);
        else if (!window || deadline.hasExpired()) promise.addResult(false);
        else {
            QTimer::singleShot(25,context,[self=shared_from_this(),context,window] { self->observe(context,window); });
            return;
        }
        promise.finish();
    }

    static QFuture<bool> wait(const Manager& manager) {
        auto check = std::make_shared<InstallationRefresh>();
        auto future = check->promise.future();
        check->promise.start();
        manager.host.onNextRefresh([weak=std::weak_ptr(check)] {
            if (auto pending = weak.lock()) pending->signalled = true;
        },true);
        QTimer::singleShot(0,manager.context,[check,context=manager.context,window=manager.window] {
            check->observe(context,window);
        });
        return future;
    }
};

// Once MO2 has been invoked the result must be a receipt even after a
// partial failure. Never erase a possibly changed target automatically.
struct Receipt {
    Change change;
    QString path, name;
    Archive source;
    QVariantMap original;
    QJsonObject result, checks;
    QString phase, checking;
    research::DirectoryId created{};
    Receipt(const Change& change, const QString& path, const QString& name, const Archive& source)
        : change(change), path(path), name(name), source(source) {
        for (auto key : {"payloadInventory","payloadHashes","nativeMetadata","downloadSidecar","downloadModel","provenance"})
            checks.insert(key,"not-run");
        result = {{"mod",name},{"path",path},{"created",QJsonValue::Null},{"existed",false},{"mode","new"},
                  {"archive",source.path.section('\\',-1)},{"backend","native"},{"files",0},
                  {"extractedMembers",source.extracted},{"undo",QJsonValue::Null}};
        for (auto key : {"filesVerified","archiveInstalled","archiveMetadataPreserved","downloadStatusVerified",
                         "nativeMetadataSaved","installationComplete","provenanceSaved","refreshRequested"})
            result.insert(key,false);
    }

    void stage(const QString& label, const QString& key={}) {
        if (!checking.isEmpty()) checks.insert(checking,"verified");
        phase = label;
        checking = key;
        if (!key.isEmpty()) checks.insert(key,"checking");
        change.record->stage("install-" + label);
    }

    QJsonObject partial() {
        QString reason = "native-install-exception";
        try { throw; }
        catch (const Refusal& e) {
            reason = e.reason;
            if (!e.receipt.isEmpty()) result.insert(e.check == "native-download-row" ? "downloadStatus" : "native", e.receipt);
        } catch (...) {}
        if (!checking.isEmpty() && checks.value(checking) == "checking") checks.insert(checking,"error");
        result.insert("checks",checks);
        result.insert("applied",false);
        result.insert("failed",true);
        result.insert("partial",true);
        result.insert("reconciliationRequired",true);
        result.insert("failureStage",phase);
        result.insert("error",change.messages("err.nativeInstall",{{"reason",reason}}));
        result.insert("targetExists",QFileInfo(path).isDir());
        return result;
    }

    MOBase::IModInterface* current(const Manager& manager) const {
        change.requireProfile(manager.host.profileName());
        auto* mod = manager.host.modList()->getMod(name);
        require(mod && mod->name() == name && samePath(mod->absolutePath(),path),"target-mismatch");
        const research::LocalFolder folder(path);
        require(folder.exists() && folder.id() == created,"target-changed");
        return mod;
    }

    void begin(const Manager& manager, const Input& input) {
        stage("native-start");
        auto native = manager.companion({{"action","install"},{"name",name},{"archive",source.path},{"files",input.files}});
        result.insert("native",native);
        stage("native-return");
        require(native.value("selectionPrepared") == true && native.value("selectedFiles").toInteger() == input.files.size(),
                "selection-unconfirmed");
        created = research::LocalFolder(path).id();
        current(manager);
        result.insert("created",true);
        result.insert("undo",QJsonObject{{"route","/mods/remove"},{"body",QJsonObject{{"mod",name}}}});
    }

    void verify(const Verified& observed) {
        require(observed.files.has_value(),observed.failure);
        const auto& files = *observed.files;
        result.insert("payloadInventory",files.delta);
        if (!files.exact() || !files.stable) {
            checks.insert(checking,"mismatch");
            throw Refusal("payload-inventory");
        }
        stage("payload-hash","payloadHashes");
        if (files.mismatchCount) {
            checks.insert(checking,"mismatch");
            throw Refusal("payload-hash");
        }
        stage("archive-recheck");
        require(observed.archive,"archive-changed");
        result.insert("files",source.evidence.value("files").toArray().size());
        result.insert("filesVerified",true);
    }

    void save(MOBase::IModInterface& mod, const QString& key, const QJsonObject& value) {
        const auto meta = research::childPath(path,"meta.ini");
        require(!disk::ReadLock(meta).missing(),"metadata-unreadable");
        const auto encoded = QString::fromUtf8(compactJson(value));
        require(mod.setPluginSetting("mo2aibridge",key,encoded),"metadata-save");
        const disk::ReadLock pin(meta);
        require(!pin.missing(),"metadata-unreadable");
        QSettings ini(meta,QSettings::IniFormat);
        ini.setFallbacksEnabled(false);
        ini.sync();
        require(mod.pluginSetting("mo2aibridge",key).toString() == encoded &&
                ini.value("Plugins/mo2aibridge/" + key).toString() == encoded && ini.status() == QSettings::NoError,
                "metadata-save-readback");
    }

    void checkpoint(MOBase::IModInterface& mod, int limit) {
        require(QDir::fromNativeSeparators(mod.installationFile()).section('/',-1) == result.value("archive").toString(),
                "archive-association");
        // This setter makes MO2 flush the current installation ID array.
        save(mod,"installCheckpoint",{{"schemaVersion",1},{"stage","payload-verified"},{"installationComplete",false},
                                      {"archiveSha256",source.digest},{"files",result.value("files")}});
        result.insert("nativeMetadataSaved",true);
        auto sourceId = [&](const QString& key) {
            const auto value = original.value(key);
            if (!value.isValid() || value.toString().isEmpty()) return 0;
            bool ok;
            const auto id = value.toInt(&ok);
            require(ok && value.typeId() != QMetaType::Bool,"source-identity-invalid");
            return id;
        };
        const int modId = sourceId("modID"), fileId = sourceId("fileID");
        if (modId > 0) require(mod.nexusId() == modId,"mod-id-readback");
        const auto game = original.value("gameName").toString();
        const auto version = original.value("version").toString();
        if (!game.isEmpty()) require(mod.gameName() == game,"game-readback");
        if (!version.isEmpty()) require(mod.version().displayString() == MOBase::VersionInfo(version).displayString(),"version-readback");
        const auto native = metadata::installed(path,limit);
        require(native.error.isEmpty(),native.error);
        bool matched = false;
        QJsonArray installed;
        for (const auto& entry : native.rows.toArray()) {
            const auto m = metadata::id(entry.toObject().value("modId"),true);
            const auto f = metadata::id(entry.toObject().value("fileId"),true);
            require(m >= 0 && f >= 0,"installed-file-identity-invalid");
            matched |= m == modId && f == fileId;
            installed.append(QJsonObject{{"modId",m},{"fileId",f}});
        }
        require(modId <= 0 || fileId <= 0 || matched,"installed-file-identity");
        source.evidence.insert("nativeMetadata",QJsonObject{{"installationFile",mod.installationFile()},
            {"version",mod.version().displayString()},{"nexusId",mod.nexusId()},{"gameName",mod.gameName()},
            {"installedFiles",installed}});
    }

    void finish(const Manager& manager) {
        stage("native-metadata","nativeMetadata");
        manager.idle();
        checkpoint(*current(manager),manager.limit);
        stage("download-sidecar","downloadSidecar");
        const auto sidecar = sourceSettings(source.path,false);
        for (auto it = original.cbegin(); it != original.cend(); ++it)
            require(sidecar.contains(it.key()) && sidecar.value(it.key()) == it.value(),"download-metadata-changed");
        result.insert("archiveMetadataPreserved",true);
        require(disk::settingBool(sidecar.value("installed")) == true &&
                disk::settingBool(sidecar.value("uninstalled",false)) == false,"download-accounting");
        result.insert("archiveInstalled",true);
        stage("download-model","downloadModel");
        result.insert("downloadStatus",manager.download(source.path,true,true));
        result.insert("downloadStatusVerified",true);
        stage("provenance-save","provenance");
        manager.idle();
        save(*current(manager),"installProvenance",source.evidence);
        result.insert("provenanceSaved",true);
        stage("refresh");
        manager.host.refresh(true);
        result.insert("refreshRequested",true);
        result.insert("installProvenance",source.evidence);
        result.insert("checks",checks);
        result.insert("installationComplete",true);
    }
};
}

QFuture<QJsonObject> Manager::install(const Change& change) const {
    const auto input = [&] {
        try { return Input(change.args,messages); }
        catch (const SelectionError&) { input::invalid(messages("err.installFiles")); }
    }();
    const auto before = preflight(*this,change,input);
    change.record->stage("install-selection");
    return QtConcurrent::run([cache=cache,args=change.args,files=input.files] {
        return cache->inspect(args,false,files);
    }).then(context,[manager=*this,change,input,before](const Archive& source) {
        source.verify();
        const auto ready = preflight(manager,change,input);
        require(before.identity == ready.identity,"native-context-mismatch");
        Receipt receipt(change,ready.path,input.name,source);
        receipt.result.insert("profileArchiveListPresent",ready.identity.value("profileArchiveListPresent"));
        receipt.result.insert("downloadBefore",manager.download(source.path,true,false));
        receipt.original = sourceSettings(source.path,true);
        receipt.original.remove("installed");
        receipt.original.remove("uninstalled");
        require(before.identity == preflight(manager,change,input).identity,"native-context-mismatch");
        QFuture<bool> waiting;
        try {
            receipt.begin(manager,input);
            receipt.stage("native-refresh");
            waiting = InstallationRefresh::wait(manager);
        } catch (...) { return QtFuture::makeReadyValueFuture(receipt.partial()); }
        return waiting.then(manager.context,[manager,receipt=std::move(receipt)](bool ready) mutable {
            try {
                require(ready,"native-refresh-timeout");
                receipt.current(manager);
                receipt.stage("payload-inventory","payloadInventory");
            } catch (...) { return QtFuture::makeReadyValueFuture(receipt.partial()); }
            auto verify = QtConcurrent::run([source=receipt.source,path=receipt.path,limit=manager.limit] {
                return observed(source,path,limit);
            });
            return verify.then(manager.context,[manager,receipt=std::move(receipt)](const Verified& verified) mutable {
                try {
                    receipt.verify(verified);
                    receipt.finish(manager);
                    return receipt.result;
                } catch (...) { return receipt.partial(); }
            });
        }).unwrap();
    }).unwrap();
}
}
