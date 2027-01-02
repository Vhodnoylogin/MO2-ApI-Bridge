#include "host_controller.h"
#include "watchdog.h"
#include "organizer_lists.h"
#include "window_info.h"
#include "request_values.h"
#include "programs.h"
#include "profile_actions.h"
#include "mod_actions.h"
#include "mod_removal.h"
#include "fomod_live.h"
#include "installation.h"
#include "update_service.h"
#include "plugin_actions.h"
#include <QtConcurrent/QtConcurrentRun>
#include <imoinfo.h>
#include <iplugingame.h>
#include <QAction>
#include <QApplication>
#include <QDir>
#include <QMessageBox>
#include <QPushButton>

namespace bridge {
namespace {
QJsonObject interfaces(MOBase::IOrganizer& host) {
    // The ABI is static. Availability of these objects depends on the live session.
    QJsonObject methods{
#include "native_interfaces.inc"
    };
    if (!host.modList()) methods.insert("IModList",QJsonArray{});
    if (!host.pluginList()) methods.insert("IPluginList",QJsonArray{});
    if (!host.profile()) methods.insert("IProfile",QJsonArray{});
    return methods;
}
}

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

QFuture<QJsonObject> HostController::run(const Change& change, int timeout) {
    const auto request = input::runRequest(change.args, messages, timeout);
    if (auto danger = change.danger(); !danger.isEmpty()) {
        danger.insert("binary", request.value("binary"));
        danger.insert("args", request.value("args"));
        return QtFuture::makeReadyValueFuture(danger);
    }
    const auto start = [this, request, change]() -> QFuture<QJsonObject> {
        change.requireProfile(host.profileName());
        const auto* game = host.managedGame();
        if (!game || !window || !launches || !window->isEnabled() || QApplication::activeModalWidget() ||
            QApplication::activePopupWidget()) input::invalid("MO2 unavailable for launch");
        auto stopped = refusal(pingHost(host, window, hooks).value("busy"), "op.run", messages);
        if (!stopped.isNull()) return QtFuture::makeReadyValueFuture(stopped.toObject());
        process::Target target(game->binaryName(), game->gameDirectory().absolutePath());
        std::shared_ptr<environment::watchdog::Files> outputs;
        QString expected;
        if (environmentService && host.isPluginEnabled(environment::Watchdog)) {
            const auto layout = environment::capture(host, window, change.instance, change.boot);
            const auto preview = programs::preview(request, layout.menu.read(), QJsonValue::Null);
            expected = QDir::toNativeSeparators(QDir::cleanPath(preview.value("effectiveBinary").toString()));
            if (!target.role(expected).isEmpty() || change.args.contains("leaseId")) {
                change.record->stage("checkFileWatchdog");
                try {
                    environment::require(!target.role(expected).isEmpty(), "Cannot identify the leased launch target");
                    outputs = std::make_shared<environment::watchdog::Files>(layout, change.args.value("leaseId").toString());
                } catch (const std::exception& e) {
                    const QJsonObject refused{{"schema", environment::watchdog::Schema}, {"profile", layout.profile},
                                              {"state","blocked"}, {"verified",false}, {"reason",QString::fromUtf8(e.what())}};
                    return QtFuture::makeReadyValueFuture(QJsonObject{{"applied",false}, {"started",false},
                        {"reason","fileWatchdogRefused"}, {"fileWatchdog",refused}});
                }
                change.check();
                change.requireProfile(host.profileName());
            }
        }
        QStringList args;
        for (const auto& arg : request.value("args").toArray()) args.append(arg.toString());
        change.record->stage("startApplication");
        const auto epoch = hooks.runGeneration() + 1;
        auto handle = hooks.start(host, request.value("binary").toString(), args, request.value("cwd").toString());
        auto pin = process::Reference::accept(handle);
        return launches->retain(change, request, std::move(target), std::move(pin),
            [this, outputs, expected, epoch, change](const std::shared_ptr<process::Launch>& launch) {
                if (environmentService) environmentService->noteDispatch(change, launch);
                if (!outputs || !launch->root.handle) return;
                const bool matches = launch->root.identity.known() &&
                    !launch->root.identity.path.compare(expected, Qt::CaseInsensitive);
                environmentService->sortAfterExit(outputs, launch, window, [this, matches, epoch] {
                    return matches && hooks.runGeneration() == epoch && !quitting;
                });
            });
    };
    if (environmentService && (environmentService->owned() || change.args.contains("leaseId"))) {
        return environmentService->authorize(change, request).then(this, [start](const QJsonObject& proof) {
            if (proof.value("ready") != true || proof.value("state") != "prepared")
                return QtFuture::makeReadyValueFuture(proof);
            return start();
        }).unwrap();
    }
    if (change.args.contains("leaseId")) input::invalid("Unknown environment lease");
    return start();
}

Host HostController::bind(const HostConfig& config) {
    Host bindings;
    auto updateChecks = std::make_shared<updates::Service>(config.values.value("updates").toObject(),messages);
    auto archives = std::make_shared<install::ArchiveCache>(config.values,messages);
    const install::Manager installer{host,window,hooks,this,config.options.instance,config.options.boot,messages,
        config.values.value("listLimit").toInt(200),archives,[this](const QString& id) {
            if (!session) return QJsonObject{};
            const auto reply = session->log().status(id);
            return reply.status == 200 ? reply.payload.toObject() : QJsonObject{};
        }};
    using enum http::Access;
    bindings.queries = {{"/api", Full}, {"/updates", Full}, {"/mods", Research}, {"/plugins", Research}, {"/dependencies", Research},
                        {"/diagnostics", Research}, {"/profiles", Research}, {"/profile", Full}, {"/profiles/capabilities", Full},
                        {"/mod/files", Research}, {"/overwrite", Research}, {"/mod", Full},
                        {"/mod/conflicts", Full}, {"/analyze", Full},
                        {"/programs", Full}, {"/windows/modals", Full}, {"/windows", Full}, {"/procs", Full},
                        {"/runtime/dll", Research}, {"/vfs", Research}, {"/origins", Full}, {"/resolve", Full},
                        {"/fomod/options",Full}, {"/install/target",Full}};
    bindings.fresh = {{"/vfsexport", Full}, {"/snapshot/diff", Research}, {"/analyze/paths", Research}, {"/run/preview", Full}, {"/mods/preview", Full},
                      {"/fomod/validate",Full}, {"/fomod/plan",Full}, {"/install/preview",Full}, {"/install/verify",Full}};
    bindings.changes = {{"/run", "run"}, {"/programs/edit", "programs"}, {"/profiles/clone", "profileClone"}, {"/profiles/select", "profileSelect"},
                        {"/profiles/rename", "profileRename"}, {"/toggle", "toggle"}, {"/refresh", "refresh"},
                        {"/mods/priority", "priority"}, {"/mods/rename", "rename"}, {"/mods/remove", "remove"},
                        {"/plugins/state", "pluginState"}, {"/plugins/order", "pluginOrder"}, {"/install","install"}};
    if (environmentService) environment::routes(bindings);
    bindings.write = [this, installer, values=config.values](const Change& change) -> QFuture<QJsonObject> {
        if (environmentService && environmentService->returning() && !change.route.startsWith("/environment/"))
            return QtFuture::makeReadyValueFuture(QJsonObject{{"applied", false}, {"reason", "environmentReturnPending"}});
        if (change.route == "/run") return run(change, values.value("timeouts").toObject().value("runWait").toInt(3600));
        if (change.route.startsWith("/environment/")) return environmentService->apply(change);
        if (environmentService && environmentService->owned())
            return QtFuture::makeReadyValueFuture(QJsonObject{{"applied", false}, {"reason", "environmentBusy"}});
        if (change.route == "/install") return installer.install(change);
        if (change.route == "/mods/remove")
            return mods::remove(host, window, hooks, change, values, this);
        if (change.route == "/programs/edit")
            return QtFuture::makeReadyValueFuture(programs::edit(host, window, change));
        if (change.route == "/plugins/state")
            return QtFuture::makeReadyValueFuture(order::activation(host, change.args, messages, &change));
        if (change.route == "/plugins/order")
            return order::applyOrder(host, change, values, hooks.refresh, this,
                [this] { return environment::available(host, window, hooks); });
        if (change.route.startsWith("/profiles/"))
            return QtFuture::makeReadyValueFuture(profiles::apply(host, window, change, values));
        if (change.route == "/toggle" || change.route == "/refresh" || change.route.startsWith("/mods/"))
            return mods::apply(host, change, values, hooks.refresh, this);
        input::invalid("Unsupported MO2 action");
    };
    bindings.windowAction = [this](const QJsonObject& body) {
        return windows::act(body, window ? quintptr(window->effectiveWinId()) : 0,
            [this, &body](quint32 pid) { return launches && launches->owns(pid, body); });
    };
    bindings.profile = [this] { return host.profileName(); };
    bindings.roots = [this](const QString& mode) { return hostRoots(host, mode); };
    if (environmentService) {
        bindings.activeLaunch = [this](const QString& lease, const QString& profile, const QString& record) {
            return environmentService && environmentService->activeLaunch(lease, profile, record);
        };
    }
    bindings.ping = [this] {
        auto result = pingHost(host, window, hooks);
        result.insert("environmentReserved", environmentService && environmentService->reserved());
        result.insert("dialogsActive", windows::dialogsActive());
        const auto busy = result.value("busy").toObject();
        const auto tracked = launches ? launches->active() : QJsonValue(QJsonValue::Null);
        const bool observed = tracked == true || !busy.value("pids").toArray().isEmpty() ||
                              !busy.value("mo2Run").toArray().isEmpty();
        result.insert("programsActive", observed ? QJsonValue(true) :
            result.value("busyKnown") == true ? tracked : QJsonValue(QJsonValue::Null));
        if (environmentService && environmentService->returning() && result.value("busy").isNull())
            result.insert("busy", QJsonObject{{"environmentReturnPending", true}, {"processScanComplete", true}});
        result.insert("downloadActivity", downloads->snapshot());
        return result;
    };
    bindings.activity = [this] { return downloads->snapshot(); };
    bindings.refreshDownloads = [this] { downloads->refresh(); };
    bindings.canClose = [this] {
        return !quitting && (!environmentService || !environmentService->reserved()) &&
               window && window->isEnabled() && windows::dialogsActive() == false && launches && launches->active() == false;
    };
    bindings.closeWindow = [this] { if (window && !quitting) window->close(); };
    bindings.read = [this, archives, installer, updateChecks, observe=bindings.ping, boot=config.options.boot, budget=config.verifyBytes, timeout=config.verifyMs, values=config.values](const QString& path, const QJsonObject& args) {
        if (path == "/updates") return updateChecks->run(updates::capture(host,args,values,messages));
        if (path == "/api") return QtFuture::makeReadyValueFuture(interfaces(host));
        if (path == "/environment") return environmentService->read(args);
        if (path.startsWith("/install/")) return installer.audit(path,args);
        if (path.startsWith("/fomod/")) return fomod::review(host,this,archives,path,args,messages);
        if (path == "/plugins/state" || path == "/plugins/order") {
            auto preview = path == "/plugins/state" ? order::activation(host, args, messages) :
                order::previewOrder(host, args, messages, values.value("orderReportLimit").toInt(20));
            preview.insert("op", path == "/plugins/state" ? "pluginState" : "pluginOrder");
            return QtFuture::makeReadyValueFuture(preview);
        }
        if (path == "/profiles/capabilities") return QtFuture::makeReadyValueFuture(profiles::capabilities(messages));
        if (path == "/mods/preview" && args.value("action") == "remove")
            return mods::removalPreview(host, args, messages, values, pingHost(host, window, hooks).value("busy"));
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
            auto pid = args.value("pid").toString().toUInt();
            const auto key = args.value("key").toString();
            const auto pin = pid ? process::Reference{} : launches->find(key);
            if (!pid) pid = pin.identity.pid;
            if (!pid) input::invalid(messages("err.needPidOrKey"));
            return QtConcurrent::run([pid, pin, key] {
                if (!pin.handle) return windows::inspect(pid);
                if (pin.liveIdentity()) {
                    auto observed = windows::inspect(pid);
                    if (pin.liveIdentity()) return observed;
                }
                return QJsonObject{{"pid", qint64(pid)}, {"windows", QJsonArray{}}, {"alive", false},
                                   {"key", key}, {"reason", "processIdentity"}};
            });
        }
        if (path == "/procs") {
            const auto ping = observe();
            return launches->read(boot, hooks.pendingLaunches(), ping.value("busy"));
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
    const auto roots = hostRoots(host, "downloads");
    HostConfig config(messages, roots);
    if (retired.size() >= config.options.maxOperations) throw std::runtime_error("Operation capacity exhausted");
    auto& options = config.options;
    auto modFields = inventory::modFields.values();
    modFields.sort();
    options.capabilities = {{"modToggleBatchLimit", config.values.value("listLimit").toInt(200)},
                            {"modListFields", QJsonArray::fromStringList(modFields)},
                            {"installBackends",QJsonArray{"native"}},{"currentInstallVerification",true},
                            {"selectedInstallPreview",true},{"selectedSourcesUnderFomod",true},
                            {"profiles", profiles::capabilities(messages)}, {"launchOperationEvidence", true},
                            {"qtModalInspection", true}, {"vfsOriginsOnly", options.pathLimit > 0}, {"modPathAnalysis", options.pathLimit > 0},
                            {"vfsArchiveOriginCoverage", true}, {"retiredOperationReadback", true}, {"drainingRestart", true}};
    options.capabilities.insert("environmentReservation", "manager-reservation/1");
    options.profiles = roots.value("profiles").toString();
    options.instance = profilesIdentity(options.profiles);
    auto wanted = host.pluginSetting(PluginName, "port").toInt();
    if (!wanted) wanted = config.port;
    if (wanted < 1 || wanted > 65535) throw std::runtime_error("Invalid Bridge port");
    http::Settings settings;
    settings.limits = config.limits;
    settings.token = Credential::generate();
    settings.observerToken = "observer-" + Credential::generate();
    if (config.researchAccess) settings.researchToken = "research-" + Credential::generate();
    const auto directory = options.runtime;
    try {
        downloads = std::make_unique<DownloadMonitor>(host, window, options.instance, options.boot, this,
            [this](const QJsonObject& state) {
                hooks.events.add("downloads." + state.value("state").toString(), {}, state);
            });
        reader = std::make_unique<OrganizerRead>(host, options.instance, options.boot,
            [this] { return hooks.mutations.observation(); }, this);
        const auto game = host.managedGame() ? host.managedGame()->gameShortName() : QString{};
        if (options.pathLimit > 0 && (game == "SkyrimSE" || game == "SkyrimVR")) {
            environmentService = std::make_unique<environment::Service>(
                environment::organizerAdapter(host, window, hooks, *reader, config), options, this);
            environment::capabilities(options, game);
            if (host.isPluginEnabled(environment::Watchdog))
                options.capabilities.insert("fileWatchdogSort", environment::watchdog::Schema);
        }
        launches = std::make_unique<process::Registry>(config.values, this);
        session = std::make_unique<Session>(options, bind(config), hooks.mutations, hooks.events, this);
        session->log().retain(retired);
        port = session->start(settings, quint16(wanted), config.attempts);
        if (!port) throw std::runtime_error("No loopback port available");
        full.publish(directory, port, wanted, settings.token);
        observer.publish(directory, port, wanted, settings.observerToken);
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
    observer.clear();
    launches.reset();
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
    halt->setEnabled(hooks.mutations.readable() && (!environmentService || !environmentService->reserved()));
    box.addButton(QMessageBox::Close);
    box.exec();
    if (box.clickedButton() == halt && hooks.mutations.readable() && (!environmentService || !environmentService->reserved())) stop();
}
}
