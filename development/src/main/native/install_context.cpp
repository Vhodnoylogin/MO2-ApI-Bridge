#include "installation.h"
#include "download_monitor.h"
#include "installer_channel.h"
#include "install_paths.h"
#include "mod_actions.h"
#include "mod_observation.h"
#include "request_values.h"
#include <imoinfo.h>
#include <idownloadmanager.h>
#include <QApplication>
#include <QCheckBox>
#include <QPushButton>

namespace bridge::install {
Input::Input(const QJsonObject& body, const Catalog& messages) {
    if ((body.contains("native") && !input::flag(body,"native",messages)) ||
        body.contains("paths") || body.contains("mode")) input::invalid(messages("err.nativeNewOnly"));
    name = mods::folderName(body.value("name").toString(),messages);
    files = mappings(body.value("files"));
    if (body.contains("selection") && !body.value("selection").isObject()) input::invalid(messages("err.installSelection"));
    path = localArchive(body.value("archive").toString(),messages);
    if (!digestValid(body.value("archiveSha256").toString())) input::invalid(messages("err.archiveHash"));
}

void Manager::idle() const {
    const auto ping = pingHost(host,window,hooks);
    if (!window || !ping.value("ok").toBool() || !ping.value("busyKnown").toBool() || !ping.value("busy").isNull())
        throw Refusal("manager-busy","native-readiness","mismatch");
    if (QApplication::activeModalWidget() || QApplication::activePopupWidget() || !window->isEnabled())
        throw Refusal("preexisting-modal","native-readiness","mismatch");
}

Target Manager::target(const QString& name, bool readiness, const Change* write) const {
    if (write) write->requireProfile(host.profileName());
    const auto mutation = hooks.mutations.observation();
    if (!write && mutation.value("active").toBool()) throw Refusal("bridge-mutation-active","bridge-mutation","mismatch");
    if (readiness) idle();
    auto identity = inventory::identity(host,instance,boot,name,false,false,messages);
    const auto root = research::localPath(host.modsPath());
    if (!samePath(root,identity.value("modsPath").toString())) throw Refusal("target-outside-mods","target","mismatch");
    const auto path = research::childPath(root,name);
    const auto existing = identity.value("target");
    if (!existing.isNull() && !samePath(existing.toObject().value("path").toString(),path))
        throw Refusal("target-model-path-mismatch","target","mismatch");
    // LocalFolder rejects a redirected folder, a file in place of a folder
    // and inaccessible parents instead of reporting an unused mod name.
    const research::LocalFolder base(root);
    if (!base.exists()) throw Refusal("target-outside-mods","target","mismatch");
    const auto present = base.child(name).exists();
    identity.insert("downloadsPath",research::localPath(host.downloadsPath()));
    // A hand-made profile may lack the file normally created by Profile.
    // MO2's first save can then invoke a foreground Windows Shell operation.
    // Report it without touching any owner profile files.
    if (!existing.isObject()) {
        QJsonValue presentList = QJsonValue::Null;
        try {
            const auto folder = research::localPath(host.profilePath());
            presentList = !disk::ReadLock(research::childPath(folder,"archives.txt")).missing();
        } catch (...) {}
        identity.insert("profileArchiveListPresent",presentList);
    }
    identity.insert("bridgeMutation",mutation);
    return {identity,path,present};
}

QJsonObject Manager::companion(const QJsonObject& task) const {
    if (!window || !host.isPluginEnabled(InstallerName)) throw Refusal("companion-disabled","native-companion");
    const auto endpoints = window->findChildren<QObject*>(EndpointName,Qt::FindDirectChildrenOnly);
    if (endpoints.size() != 1 || endpoints.first()->thread() != window->thread())
        throw Refusal("companion-unavailable","native-companion");
    auto request = task;
    request.insert("roots",roots(host));
    QJsonObject reply;
    if (!QMetaObject::invokeMethod(endpoints.first(),"submit",Qt::DirectConnection,Q_RETURN_ARG(QJsonObject,reply),
                                   Q_ARG(QJsonObject,request)) || reply.isEmpty())
        throw Refusal("companion-unavailable","native-companion");
    if (reply.contains("failure")) throw Refusal(reply.value("failure").toString(),"native-companion","unavailable",reply);
    if (task.value("action") == "check" && reply.value("available") != true)
        throw Refusal("companion-unavailable","native-companion");
    return reply;
}

namespace {
// MO2's refreshList() also recycles unrelated orphan .meta files. Do not
// initiate that housekeeping operation as a side effect of a Bridge install.
void checkRefresh(const QString& root) {
    const auto directory = research::LocalFolder(research::localPath(root));
    const auto files = directory.entries();
    QSet<QString> present;
    for (const auto& row : files)
        if (!row.directory && !row.redirected) present.insert(row.name.toCaseFolded());
    for (const auto& row : files) {
        if (row.directory || !row.name.endsWith(".meta",Qt::CaseInsensitive)) continue;
        if (row.redirected || !present.contains(row.name.chopped(5).toCaseFolded()))
            throw Refusal("download-refresh-would-remove-metadata","native-download-row");
    }
}
}

QJsonObject Manager::download(const QString& path, bool refresh, bool requireInstalled) const {
    if (refresh) {
        // A loaded, current row is already the independent observation we need.
        // Refresh only for a missing or stale row. Never retry an installation.
        try {
            auto row = download(path,false,requireInstalled);
            // An install by full path may update the sidecar only. Detect a
            // conflicting refresh before creating the target in that case.
            if (!requireInstalled && !row.value("installed").toBool()) checkRefresh(host.downloadsPath());
            return row;
        }
        catch (const Refusal& error) {
            if (error.reason != "download-row-missing" && error.reason != "download-not-installed") throw;
        }
    }
    QJsonObject result{{"verified",false},{"found",false},{"installed",false},
                       {"nativeRefreshInvoked",false},{"requireInstalled",requireInstalled}};
    const auto check = [&](bool ok, const QString& why) {
        if (!ok) throw Refusal(why,"native-download-row","unavailable",result);
    };
    try {
        check(!QApplication::activeModalWidget(),"preexisting-modal");
        check(inDownloads(path,host.downloadsPath()),"archive-outside-downloads");
        const auto controls = [&](bool clickable) {
            check(window && (!clickable || window->isEnabled()),"download-window-unavailable");
            auto* model = downloadModel(window,host.appVersion().canonicalString());
            const auto buttons = window->findChildren<QPushButton*>("btnRefreshDownloads");
            const auto boxes = window->findChildren<QCheckBox*>("showHiddenBox");
            check(model && buttons.size() == 1 && boxes.size() == 1 && (!clickable || buttons.first()->isEnabled()),
                  "download-controls-unavailable");
            return std::tuple{model,buttons.first(),boxes.first()->isChecked()};
        };
        auto [model,button,hidden] = controls(refresh);
        if (refresh) {
            checkRefresh(host.downloadsPath());
            result.insert("nativeRefreshInvoked",true);
            button->click();
            const auto current = controls(false);
            model = std::get<0>(current);
            check(std::get<2>(current) == hidden,"download-preference-changed");
        }
        auto* manager = host.downloadManager();
        check(manager,"download-manager-unavailable");
        int match = -1;
        QString archive;
        for (int row = 0; row < model->rowCount(); ++row) {
            QString filename;
            try { filename = manager->downloadPath(row); }
            catch (...) { continue; } // Pending requests have no local filename.
            if (!samePath(filename,path)) continue;
            check(match < 0,"download-row-not-unique");
            match = row;
            archive = filename;
        }
        check(match >= 0,"download-row-missing");
        const auto raw = model->index(match,1).data();
        const auto label = raw.toString();
        const auto installed = QCoreApplication::translate("DownloadList","Installed");
        result.insert("archive",archive);
        result.insert("sourceRow",match);
        result.insert("found",true);
        result.insert("status",label);
        result.insert("expectedStatus",installed);
        result.insert("model","DownloadList");
        result.insert("identity","IDownloadManager.downloadPath(sourceRow)");
        check(raw.typeId() == QMetaType::QString && completedDownloadLabel(label),"download-not-complete");
        check(!requireInstalled || label == installed,"download-not-installed");
        result.insert("verified",true);
        result.insert("installed",label == installed);
        return result;
    } catch (const Refusal&) { throw; }
    catch (...) { throw Refusal(refresh ? "download-refresh-unavailable" : "download-observation-unavailable",
                                "native-download-row","unavailable",result); }
}
}
