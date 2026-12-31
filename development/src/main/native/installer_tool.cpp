#include "host_config.h"
#include "installer_channel.h"
#include "install_paths.h"
#include "local_input.h"
#include <iplugininstallersimple.h>
#include <imoinfo.h>
#include <imodlist.h>
#include <QApplication>
#include <QMainWindow>
#include <QPointer>
#include <QProgressDialog>
#include <QScopeGuard>
#include <QThread>

namespace {
using namespace bridge;
using namespace bridge::install;
using namespace MOBase;

struct Plan {
    QString archive, name;
    QJsonArray files;
    bool started = false, bound = false, used = false;
    QJsonObject receipt{{"native",true},{"nativeStartObserved",false},{"installerInvoked",false},
                        {"selectionPrepared",false},{"selectedFiles",0},{"cancelledDialogs",QJsonArray{}},
                        {"progressWindowSuppressed",false}};
    void failure(const QString& code) {
        if (!receipt.contains("failure")) receipt.insert("failure",code);
    }
};

// Only the exact MO2 2.5.2 installation progress dialog is eligible, and
// only after our one-shot selection has been accepted. No prompt, warning,
// password or error dialog is hidden, rejected or answered by this filter.
class Progress final : public QObject {
    QWidget* owner;
    Plan& plan;
    QPointer<QProgressDialog> recognized;
public:
    Progress(QWidget* parent, Plan& active) : owner(parent), plan(active) {
        qApp->installEventFilter(this);
    }
    ~Progress() override { qApp->removeEventFilter(this); }
    bool eventFilter(QObject* object, QEvent* event) override {
        if (event->type() != QEvent::Polish && event->type() != QEvent::Show) return false;
        if (plan.receipt.value("selectionPrepared") != true) return false;
        auto* progress = qobject_cast<QProgressDialog*>(object);
        if (!progress || progress->metaObject() != &QProgressDialog::staticMetaObject ||
            progress->parentWidget() != owner || progress->autoReset() ||
            progress->minimumSize() != QSize(600,100) || progress->maximumSize() != progress->minimumSize() ||
            !progress->isModal() || (recognized && recognized != progress)) return false;
        recognized = progress;
        progress->setAttribute(Qt::WA_ShowWithoutActivating);
        progress->setAttribute(Qt::WA_DontShowOnScreen);
        plan.receipt.insert("progressWindowSuppressed",true);
        return false;
    }
};

bool unused(IOrganizer& host, const QString& name) {
    if (!research::validPart(name) || name != name.trimmed() || host.modList()->getMod(name)) return false;
    const research::LocalFolder root(research::localPath(host.modsPath()));
    if (!root.exists()) return false;
    for (const auto& info : root.entries()) if (!info.name.compare(name,Qt::CaseInsensitive)) return false;
    return true;
}

// The host and installer have different OrganizerProxy objects. Bind the
// endpoint to this main window, and require identical roots at invocation.
// Only value types cross the plugin boundary.
class Endpoint final : public QObject {
    Q_OBJECT
public:
    std::function<QJsonObject(QJsonObject)> action;
    explicit Endpoint(QMainWindow* window) : QObject(window) { setObjectName(EndpointName); }
    Q_INVOKABLE QJsonObject submit(QJsonObject input) {
        try { return action(std::move(input)); }
        catch (...) { return {{"failure","native-install-exception"}}; }
    }
};
}

class SelectionInstaller final : public IPluginInstallerSimple {
    Q_OBJECT
    Q_PLUGIN_METADATA(IID "com.tannin.ModOrganizer.PluginInstallerSimple/1.0")
    Q_INTERFACES(MOBase::IPlugin MOBase::IPluginInstaller MOBase::IPluginInstallerSimple)
    Catalog messages = hostCatalog();
    QPointer<Endpoint> channel;
    IOrganizer* org = nullptr;
    Plan* plan = nullptr;

    QJsonObject submit(const QJsonObject& input) {
        if (!qApp || QThread::currentThread() != qApp->thread() || !org || !channel ||
            channel->parent() != parentWidget() || !manager() || !org->isPluginEnabled(this) ||
            !org->isPluginEnabled(PluginName) || input.value("roots") != roots(*org))
            return {{"failure","companion-unavailable"}};
        if (plan) return {{"failure","native-install-active"}};
        if (input.value("action") == "check") return {{"available",true}};
        if (input.value("action") != "install" || QApplication::activeModalWidget() ||
            QApplication::activePopupWidget() || !parentWidget()->isEnabled()) return {{"failure","native-ui-busy"}};
        const auto version = org->appVersion().canonicalString();
        if (version != "2.5.2.0" && version != "2.5.2") return {{"failure","unsupported-host"}};
        Plan active{input.value("archive").toString(),input.value("name").toString(),mappings(input.value("files"))};
        if (!unused(*org,active.name) || !inDownloads(active.archive,org->downloadsPath()))
            return {{"failure","target-or-source-changed"}};
        plan = &active;
        const auto reset = qScopeGuard([this] { plan = nullptr; });
        Progress progress(parentWidget(),active);
        try {
            auto* mod = org->installMod(active.archive,active.name);
            if (active.receipt.value("selectionPrepared") != true) active.failure("companion-not-invoked");
            else if (!mod) active.failure("native-install-failed");
            else if (mod->name() != active.name ||
                     !samePath(mod->absolutePath(),QDir(org->modsPath()).filePath(active.name)))
                active.failure("native-target-mismatch");
        } catch (...) { active.failure("native-install-exception"); }
        return active.receipt;
    }
public:
    ~SelectionInstaller() override { delete channel.data(); }
    bool init(IOrganizer* host) override {
        if (!host || org || QFileInfo::exists(dataDirectory() + "/__init__.py")) return false;
        org = host;
        return host->onUserInterfaceInitialized([self = QPointer<SelectionInstaller>(this)](QMainWindow* main) {
            if (!self || !main || self->channel || self->parentWidget() != main || !self->manager()) return;
            self->channel = new Endpoint(main);
            self->channel->action = [self](const QJsonObject& body) { return self->submit(body); };
        });
    }
    QString name() const override { return InstallerName; }
    QString localizedName() const override { return messages("plugin.nativeInstallerName"); }
    QString author() const override { return "Vhodnoylogin"; }
    VersionInfo version() const override { return {0,0,1}; }
    QString description() const override { return messages("plugin.nativeInstallerDescription"); }
    QList<PluginSetting> settings() const override { return {}; }
    unsigned int priority() const override { return UINT_MAX; }
    bool isManualInstaller() const override { return false; }
    void onInstallationStart(const QString& archive, bool again, IModInterface* current) override {
        if (!plan) return;
        const auto matches = samePath(archive,plan->archive);
        plan->bound = matches && !again && !current && !plan->started;
        plan->started = true;
        plan->receipt.insert("nativeStartObserved",matches);
        if (!plan->bound) plan->failure("native-context-mismatch");
    }
    bool isArchiveSupported(std::shared_ptr<const IFileTree>) const override {
        return plan && plan->bound;
    }
    EInstallResult install(GuessedValue<QString>& modName, std::shared_ptr<IFileTree>& tree, QString&, int&) override {
        if (!plan || !plan->bound) return RESULT_CANCELED;
        auto cancel = [&](const QString& why) {
            plan->failure(why);
            return RESULT_CANCELED;
        };
        plan->receipt.insert("installerInvoked",true);
        try {
            if (plan->used || !tree || plan->receipt.contains("failure")) return cancel("selection-unavailable");
            plan->used = true;
            if (!unused(*org,plan->name)) return cancel("target-exists");
            auto selected = tree->createOrphanTree();
            if (!selected) return cancel("selection-tree");
            for (const auto& file : std::as_const(plan->files)) {
                const auto row = file.toObject();
                const auto source = tree->find(row.value("source").toString());
                if (!source || !source->isFile()) return cancel("source-not-file");
                if (!selected->copy(source,row.value("destination").toString())) return cancel("copy-failed");
            }
            modName.update(plan->name,GUESS_USER);
            if (static_cast<const QString&>(modName) != plan->name) return cancel("native-name-changed");
            // Keep MO2's own ArchiveFileTree and its native member indices.
            if (!tree->clear()) return cancel("cannot-prepare-selection");
            tree->merge(selected);
            plan->receipt.insert("selectionPrepared",true);
            plan->receipt.insert("selectedFiles",plan->files.size());
            return RESULT_SUCCESS;
        } catch (...) { return cancel("selection-failed"); }
    }
};
#include "installer_tool.moc"
