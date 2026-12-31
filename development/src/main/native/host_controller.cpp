#include "host_controller.h"
#include "organizer_lists.h"
#include "window_info.h"
#include "request_values.h"
#include "programs.h"
#include "profile_actions.h"
#include "mod_actions.h"
#include <QtConcurrent/QtConcurrentRun>
#include <imoinfo.h>
#include <iplugingame.h>
#include <QAction>
#include <QApplication>
#include <QMessageBox>
#include <QPushButton>

namespace bridge {
HostController::HostController(MOBase::IOrganizer& organizer, Catalog catalog, QObject* parent)
    : QObject(parent), host(organizer), messages(std::move(catalog)), hooks(host, this) {
    QPointer<HostController> self(this);
    if (!host.onUserInterfaceInitialized([self](QMainWindow* main) { if (self) self->ready(main); }))
        throw std::runtime_error("Cannot register MO2 initialization callback");
    connect(qApp, &QCoreApplication::aboutToQuit, this, [this] {
        quitting = true;
        stop();
    });
}

HostController::~HostController() {
    quitting = true;
    if (analysis) delete analysis.data();
    stop();
}

void HostController::ready(QMainWindow* main) {
    if (!main || window || quitting) return;
    window = main;
    auto* action = new QAction(main);
    action->setObjectName(AnalysisAction);
    connect(action, &QAction::triggered, this, &HostController::showAnalysis);
    connect(this, &QObject::destroyed, action, &QObject::deleteLater);
    connect(main, &QObject::destroyed, this, [this] { quitting = true; stop(); });
    try { start(); }
    catch (const std::exception& e) { qWarning() << PluginName << e.what(); }
    catch (...) { qWarning() << PluginName << "could not start"; }
}

Host HostController::bind(const HostConfig& config) {
    Host bindings;
    using enum http::Access;
    bindings.queries = {{"/mods", Research}, {"/plugins", Research}, {"/dependencies", Research},
                        {"/diagnostics", Research}, {"/profiles", Research}, {"/profile", Full}, {"/profiles/capabilities", Full},
                        {"/mod/files", Research}, {"/overwrite", Research}, {"/mod", Full},
                        {"/mod/conflicts", Full}, {"/analyze", Full},
                        {"/programs", Full}, {"/windows/modals", Full}, {"/windows", Full}, {"/procs", Full},
                        {"/runtime/dll", Research}, {"/vfs", Research}, {"/origins", Full}, {"/resolve", Full}};
    bindings.fresh = {{"/snapshot/diff", Research}, {"/analyze/paths", Research}, {"/run/preview", Full}, {"/mods/preview", Full}};
    bindings.changes = {{"/profiles/clone", "profileClone"}, {"/profiles/select", "profileSelect"},
                        {"/profiles/rename", "profileRename"}, {"/toggle", "toggle"}, {"/refresh", "refresh"},
                        {"/mods/priority", "priority"}, {"/mods/rename", "rename"}};
    if (environmentService) {
        bindings.queries.insert("/environment", Full);
        bindings.changes.insert("/environment/prepare", "environmentPrepare");
        bindings.changes.insert("/environment/restore", "environmentRestore");
    }
    bindings.write = [this, values=config.values](const Change& change) -> QFuture<QJsonObject> {
        if (change.route.startsWith("/environment/")) return environmentService->apply(change);
        if (environmentService && environmentService->owned())
            return QtFuture::makeReadyValueFuture(QJsonObject{{"applied", false}, {"reason", "environmentBusy"}});
        if (change.route.startsWith("/profiles/"))
            return QtFuture::makeReadyValueFuture(profiles::apply(host, window, change, values));
        if (change.route == "/toggle" || change.route == "/refresh" || change.route.startsWith("/mods/"))
            return mods::apply(host, change, values, hooks.refresh, this);
        input::invalid("Unsupported MO2 action");
    };
    bindings.profile = [this] { return host.profileName(); };
    bindings.roots = [this](const QString& mode) { return hostRoots(host, mode); };
    bindings.ping = [this] {
        auto result = pingHost(host, window, hooks);
        result.insert("downloadActivity", downloads->snapshot());
        return result;
    };
    bindings.activity = [this] { return downloads->snapshot(); };
    bindings.refreshDownloads = [this] { downloads->refresh(); };
    bindings.canClose = [this] {
        return !quitting && (!environmentService || !environmentService->owned()) && window && window->isEnabled() && !QApplication::activeModalWidget() &&
               !QApplication::activePopupWidget();
    };
    bindings.closeWindow = [this] { if (window && !quitting) window->close(); };
    bindings.read = [this, boot=config.options.boot, budget=config.verifyBytes, timeout=config.verifyMs, values=config.values](const QString& path, const QJsonObject& args) {
        if (path == "/environment") return environmentService->read();
        if (path == "/profiles/capabilities") return QtFuture::makeReadyValueFuture(profiles::capabilities(messages));
        if (path == "/mods/preview") return QtFuture::makeReadyValueFuture(
            mods::preview(host, args, messages, pingHost(host, window, hooks).value("busy"),
                          values.value("listLimit").toInt(200)));
        if (path == "/programs" || path == "/run/preview") {
            const auto preview = path == "/run/preview";
            const auto request = preview ? input::runRequest(args, messages, values.value("timeouts").toObject()
                                                    .value("runWait").toInt(3600)) : QJsonObject{};
            const auto blocked = preview ? refusal(pingHost(host, window, hooks).value("busy"), "op.run", messages) : QJsonValue{};
            return QtConcurrent::run([request, sample = programs::capture(host, window), blocked, preview] {
                const auto list = sample.read();
                return preview ? programs::preview(request, list, blocked) : list;
            });
        }
        if (path == "/windows/modals") return QtFuture::makeReadyValueFuture(windows::dialogs());
        if (path == "/windows") {
            const auto pid = args.value("pid").toString().toUInt();
            if (!pid) input::invalid(messages("err.needPidOrKey"));
            return QtConcurrent::run([pid] { return windows::inspect(pid); });
        }
        if (path == "/procs") {
            const auto ping = pingHost(host, window, hooks);
            return QtFuture::makeReadyValueFuture(QJsonObject{{"procs", QJsonArray{}}, {"running", 0},
                {"launchedByMO2", QJsonArray::fromStringList(hooks.pendingLaunches())},
                {"busy", ping.value("busy")}, {"serverBootId", boot}});
        }
        if (path == "/snapshot") return QtFuture::makeReadyValueFuture(reader->snapshot());
        if (path == "/vfs/lookup") return QtFuture::makeReadyValueFuture(reader->lookup(args));
        if (path == "/vfs/verify" || path == "/runtime/dll") return reader->verify(args, budget, timeout, path == "/runtime/dll");
        return reader->query(path, args, messages, values);
    };
    return bindings;
}

void HostController::start() {
    if (session) return;
    if (quitting || !window) throw std::runtime_error("MO2 unavailable");
    if (!hooks.mutations.readable()) throw std::runtime_error("Earlier Bridge session still draining");
    for (const auto& old : std::as_const(retired))
        if (!old->terminal()) throw std::runtime_error("Operation still draining");
    HostConfig config(messages);
    if (retired.size() >= config.options.maxOperations) throw std::runtime_error("Operation capacity exhausted");
    auto& options = config.options;
    auto modFields = inventory::modFields.values();
    modFields.sort();
    options.capabilities = {{"modToggleBatchLimit", config.values.value("listLimit").toInt(200)},
                            {"modListFields", QJsonArray::fromStringList(modFields)},
                            {"profiles", profiles::capabilities(messages)}, {"qtModalInspection", true}, {"vfsOriginsOnly", options.pathLimit > 0}, {"modPathAnalysis", options.pathLimit > 0},
                            {"vfsArchiveOriginCoverage", true}, {"retiredOperationReadback", true}, {"drainingRestart", true}};
    options.profiles = hostRoots(host, {}).value("profiles").toString();
    options.instance = profilesIdentity(options.profiles);
    auto wanted = host.pluginSetting(PluginName, "port").toInt();
    if (!wanted) wanted = config.port;
    if (wanted < 1 || wanted > 65535) throw std::runtime_error("Invalid Bridge port");
    http::Settings settings;
    settings.limits = config.limits;
    settings.token = Credential::generate();
    if (config.researchAccess) settings.researchToken = "research-" + Credential::generate();
    const auto directory = dataDirectory();
    try {
        downloads = std::make_unique<DownloadMonitor>(host, window, options.instance, options.boot, this,
            [this](const QJsonObject& state) {
                hooks.events.add("downloads." + state.value("state").toString(), {}, state);
            });
        reader = std::make_unique<OrganizerRead>(host, options.instance, options.boot,
            [this] { return hooks.mutations.observation(); }, this);
        const auto game = host.managedGame() ? host.managedGame()->gameShortName() : QString{};
        if (options.pathLimit > 0 && (game == "SkyrimSE" || game == "SkyrimVR")) {
            environmentService = std::make_unique<environment::Service>(host, window, hooks, *reader, config, this);
            options.capabilities.insert("environment", environment::Schema);
            options.capabilities.insert("environmentScope", "profile-vfs-deployment/1");
        }
        session = std::make_unique<Session>(options, bind(config), hooks.mutations, hooks.events, this);
        session->log().retain(retired);
        port = session->start(settings, quint16(wanted), config.attempts);
        if (!port) throw std::runtime_error("No loopback port available");
        full.publish(directory, port, wanted, settings.token);
        if (config.researchAccess) research.publish(directory, port, wanted, settings.researchToken);
    } catch (...) {
        stop();
        throw;
    }
}

void HostController::stop() {
    if (session) {
        session->stop();
        retired = session->log().retire();
        session.reset();
    }
    full.clear();
    research.clear();
    environmentService.reset();
    reader.reset();
    downloads.reset();
    port = 0;
}

void HostController::showAnalysis() {
    if (!window || quitting) return;
    try {
        if (!analysis) {
            analysis = new ProfileAnalysis(window, messages,
                [this] { return session ? &session->researchApi() : nullptr; }, [this] { return host.profileName(); });
            connect(analysis, &QDialog::finished, this, [this] { analysis.clear(); });
            analysis->start();
        }
        analysis->showNormal();
        analysis->raise();
        analysis->activateWindow();
    } catch (const std::exception& e) { qWarning() << PluginName << e.what(); }
    catch (...) { qWarning() << PluginName << "Research dialog unavailable"; }
}

void HostController::display() {
    if (quitting || !window) return;
    const auto title = messages("plugin.displayName");
    try { start(); }
    catch (const std::exception& e) {
        QMessageBox::critical(window, title, messages("dialog.startFailed",
            {{"error", QString::fromUtf8(e.what())}, {"log", "MO2"}}));
        return;
    }
    const auto pending = hooks.pendingLaunches();
    if (!pending.isEmpty() && QMessageBox::question(window, title, messages("dialog.stuck", {{"run", pending.join('\n')}}),
        QMessageBox::Reset | QMessageBox::Cancel, QMessageBox::Cancel) == QMessageBox::Reset) hooks.resetLaunches();
    if (!session || !window) return;
    QMessageBox box(window);
    box.setWindowTitle(title);
    box.setTextFormat(Qt::PlainText);
    box.setText(messages("dialog.listening", {{"port", QString::number(port)}, {"token", full.location()},
                                             {"state", messages("dialog.running")}}));
    auto* halt = box.addButton(messages("dialog.stopButton"), QMessageBox::DestructiveRole);
    halt->setEnabled(!environmentService || !environmentService->owned());
    box.addButton(QMessageBox::Close);
    box.exec();
    if (box.clickedButton() == halt && (!environmentService || !environmentService->owned())) stop();
}
}
