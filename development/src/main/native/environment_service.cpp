#include "environment_service.h"
#include "launch_registry.h"
#include "watchdog.h"
#include <QMainWindow>
#include <QPointer>
#include "environment_stage.h"
#include "environment_guards.h"
#include "environment_return.h"
#include "session.h"
#include <QDeadlineTimer>
#include <QException>
#include <QTimer>
#include <QFileInfo>
#include <QtConcurrent/QtConcurrentRun>

namespace bridge::environment {
namespace {
using Future = QFuture<QJsonObject>;
Future done(const QJsonObject& result) { return QtFuture::makeReadyValueFuture(result); }
QString reason(std::exception_ptr e = std::current_exception()) {
    while (e) {
        try { std::rethrow_exception(e); }
        catch (const QUnhandledException& wrapped) { e = wrapped.exception(); }
        catch (const std::exception& error) { return QString::fromUtf8(error.what()).left(1024); }
        catch (...) { break; }
    }
    return "Environment observation failed";
}
template<class F>
Future recover(Future work, QObject* owner, F handler) {
    return work.then(owner, [handler](Future result) {
        try { return done(result.result()); }
        catch (...) { return handler(reason()); }
    }).unwrap();
}

struct Wait : std::enable_shared_from_this<Wait> {
    QDeadlineTimer deadline{7000};
    QPromise<bool> reply;
    int hits = 0;
    std::function<bool()> ready;
    void poll(QObject* owner) {
        try {
            hits = ready() ? hits + 1 : 0;
            if (!deadline.hasExpired() && hits < 2) {
                QTimer::singleShot(50, owner, [owner, self = shared_from_this()] { self->poll(owner); });
                return;
            }
        } catch (...) { hits = 0; }
        reply.addResult(hits >= 2);
        reply.finish();
    }
};
}

struct Service::Assignment {
    Options request;
    TestProfile profile;
    std::optional<Registry> registry;
    std::shared_ptr<StagedPlugins> plugins;
    std::shared_ptr<OriginalInputs> originals;
    QJsonArray originalMappings;
    PassiveSettings passive;
    Layout before, prepared;
    bool registered = false, confirmed = false;
    QJsonObject order, originalOrder, checks;
    Proof proof;
    std::optional<LaunchedPluginList> pluginList;
    QString gameListDigest, launchOperation;
    std::shared_ptr<process::Launch> launch;
    std::optional<Deployment> deployment;
    QJsonObject sortReceipt;
    QString fault;
};

Service::Service(Adapter adapter, const SessionOptions& options, QObject* parent)
    : QObject(parent), ui(std::move(adapter)), instance(options.instance), boot(options.boot),
      resourceDirectory(options.runtime),
      capacity(options.pathLimit), messages(options.messages) {}

void Service::check(const Ticket& ticket, const Writer& writer) const {
    require(current == ticket, "Environment lease changed");
    if (writer) writer->check();
    else require(ui.mutations.readable().has_value(), "Environment mutation active");
    require(ui.idle(), "MO2, its profile or a process is busy");
}
QJsonObject Service::status(const Ticket& ticket, QString state, QJsonObject evidence) const {
    QJsonObject row{{"schema", Schema}, {"instanceId", instance}, {"serverBootId", boot}, {"leaseId", QJsonValue::Null}};
    if (ticket) {
        row = ticket->request.lease.identity(ticket->before);
        row.insert("originalProfile", ticket->before.profile);
        if (!ticket->launchOperation.isEmpty()) row.insert("launchOperationId", ticket->launchOperation);
        row.insert("testProfile", ticket->profile.name);
    }
    row.insert("profile", ui.profile());
    row.insert("state", state);
    row.insert("ready", state == "prepared" || state == "restored");
    row.insert("recoveryRequired", false);
    if (ticket && !ticket->sortReceipt.isEmpty()) evidence.insert("fileWatchdogRun", ticket->sortReceipt);
    row.insert("evidence", evidence);
    return row;
}
QJsonObject Service::blocked(const Ticket& ticket, const QString& why, bool recovery) const {
    auto evidence = ticket ? ticket->checks : QJsonObject{};
    if (!evidence.isEmpty()) {
        evidence.insert("profileReady", false);
        evidence.insert("vfsReady", false);
        evidence.remove("stagedPlugins");
        evidence.remove("requirements");
        evidence.remove("configProtection");
        evidence.remove("originalSaves");
    }
    if (ticket && (ticket->request.fixture || ticket->request.selection || !ticket->request.calibration.isEmpty() ||
                   ticket->profile.ownedSaves || ticket->profile.screenshots || ticket->request.activationHand)) {
        // A previous observation cannot establish current activation or save integrity.
        auto profile = evidence.value("profile").toObject();
        profile.remove("saveFixture");
        profile.remove("ownedSaves");
        profile.remove("screenshots");
        profile.remove("activationHandStartupFixture");
        profile.remove("vrCalibration");
        if (ticket->request.selection) profile.insert("activationVerified", false);
        evidence.insert("profile", profile);
    }
    auto out = status(ticket, "blocked", evidence);
    out.insert("reason", recovery ? "environmentRecovery" : "environmentRefused");
    out.insert("error", why);
    out.insert("applied", false);
    out.insert("recoveryRequired", recovery);
    return out;
}
QFuture<bool> Service::settled() {
    auto wait = std::make_shared<Wait>();
    wait->ready = [this] { return ui.idle(); };
    auto result = wait->reply.future();
    wait->reply.start();
    QTimer::singleShot(50, this, [this, wait] { wait->poll(this); });
    return result;
}

void Service::checkActivation(const Ticket& ticket, const QJsonObject& order) const {
    auto& profile = ticket->profile;
    const auto& requirements = ticket->request.requirements;
    const auto activation = ui.activation(profile.reduction.has_value() || requirements.needsPlugins());
    profile.checkActiveMods(activation.mods);
    requirements.check(activation, order);
    if (profile.reduction) profile.reduction->confirm(activation, ui.primary());
}

Future Service::inspectNow(const Ticket& ticket, const Writer& writer, bool initial) {
    check(ticket, writer);
    const auto layout = ui.sample();
    require(layout.profile == ticket->profile.name && layout.profiles == ticket->before.profiles &&
            layout.game == ticket->before.game && layout.gameId == ticket->before.gameId,
            "Active test profile or game changed");
    const auto order = ui.order();
    require(initial || (ticket->confirmed && layout.sameHost(ticket->prepared) && order == ticket->order),
            "Manager, profile or in-memory order changed");
    checkActivation(ticket, order);
    if (initial && ticket->profile.reduction) {
        // MO2 normally serializes the complete list (including forced masters
        // and inactive registrations) at first launch. Have its own writer do
        // this once in our selected copy before freezing the deployment proof.
        require(writer && ticket->registered && !ticket->confirmed && layout.profile != ticket->before.profile &&
                layout.profile != ticket->request.lease.source, "Cannot persist a non-test profile");
        writer->record->stage("persistTestSelection");
        ticket->profile.verify(layout, ticket->request.lease, true);
        ui.persistSelection(layout);
        check(ticket, writer);
        require(layout.sameHost(ui.sample()) && order == ui.order(), "MO2 changed while saving test profile order");
        checkActivation(ticket, order);
    }
    if (writer) writer->record->stage("checkEnvironment");
    return QtConcurrent::run([layout, profile = ticket->profile, lease = ticket->request.lease,
                              registry = ticket->registry, plugins = ticket->plugins, originals = ticket->originals] {
        if (registry) registry->recheck();
        if (profile.calibration) profile.calibration->checkSource();
        profile.verify(layout, lease, true);
        const auto proof = inspect(layout, lease);
        if (profile.fixture) profile.fixture->audit();
        if (profile.ownedSaves) profile.ownedSaves->audit();
        if (originals) originals->verify(profile.ownedSaves.get());
        if (profile.screenshots) profile.screenshots->checkFiles(true);
        if (plugins) plugins->audit();
        return proof;
    }).then(this, [this, ticket, writer, initial, layout, order](const Proof& proof) -> Future {
        check(ticket, writer);
        require(layout.sameHost(ui.sample()) && order == ui.order(), "Environment changed during root audit");
        require(initial || ticket->proof.evidence.value("profileOrder") == proof.evidence.value("profileOrder"),
                "The temporary profile order files changed");
        require(initial || ticket->proof == proof, "Deployment, inputs or manager settings changed");
        if (writer) writer->record->stage("checkVfs");
        return vfs(ui.verify, layout, ticket->request.pins, writer ? &*writer : nullptr)
            .then(this, [this, ticket, writer, initial, layout, order, proof](const QJsonObject& checks) {
                check(ticket, writer);
                require(layout.sameHost(ui.sample()) && order == ui.order(), "Environment changed during VFS audit");
                checkActivation(ticket, order);
                if (ticket->plugins) ticket->plugins->checkIdentities();
                ticket->profile.verify(layout, ticket->request.lease, true);
                auto evidence = proof.evidence;
                auto receipt = ticket->profile.receipt();
                if (!ticket->gameListDigest.isEmpty())
                    receipt.insert("pluginsRewriteSha256", ticket->gameListDigest);
                evidence.insert("profile", receipt);
                evidence.insert("profileReady", true);
                evidence.insert("vfsReady", checks.value("mismatches") == 0);
                evidence.insert("vfs", checks);
                evidence.insert("observedOrder", order);
                ticket->request.requirements.describe(evidence, order);
                if (ticket->originals)
                    ticket->originals->describe(evidence, false, bool(ticket->profile.ownedSaves));
                if (ticket->plugins && checks.value("mismatches") == 0)
                    evidence.insert("stagedPlugins", ticket->plugins->receipt(false));
                ticket->checks = evidence;
                require(checks.value("mismatches") == 0, "VFS pin mismatch");
                if (initial) {
                    // Only internally requested DevBench pins may omit their
                    // real path on the first observation. Freeze it for retries.
                    auto& pins = ticket->request.pins;
                    const auto rows = checks.value("items").toArray();
                    for (qsizetype i = 0; i < pins.size(); ++i) {
                        auto pin = pins.at(i).toObject();
                        if (pin.take("resolveOnPrepare") != true) continue;
                        pin.insert("real", key(rows.at(i).toObject().value("real").toString()));
                        pins[i] = pin;
                    }
                    ticket->prepared = layout;
                    ticket->proof = proof;
                    ticket->order = order;
                    ticket->confirmed = true;
                }
                return status(ticket, "prepared", evidence);
            });
    }).unwrap();
}

Future Service::prepare(const Ticket& ticket, const Change& change) {
    check(ticket, change);
    const auto& layout = ticket->before;
    const auto& lease = ticket->request.lease;
    require(layout.gameId == (lease.vr() ? "SkyrimVR" : "SkyrimSE"), "Runtime and game do not match");
    const auto& request = ticket->request;
    // File Watchdog drains Overwrite after SKSE exits. Refuse this combination
    // before publishing even a temporary DLL or selecting a disposable profile.
    require(request.plugins.isEmpty() || layout.managers.value(Watchdog) != true,
            "File Watchdog owns Overwrite during a run. Use a dedicated test mod instead of stagedPlugins");
    if (request.calibration.isEmpty() && request.plugins.isEmpty() && !request.screenshots &&
        !request.protectConfigs && !request.originalSaves)
        return createCopy(ticket, change);
    struct Resolved {
        std::optional<Registry> registry;
        std::shared_ptr<ScreenGuard> screenshots;
        std::optional<Calibration> calibration;
        std::shared_ptr<StagedPlugins> plugins;
        std::shared_ptr<OriginalInputs> originals;
    };
    change.record->stage("checkRegisteredResources");
    const auto documents = request.originalSaves ? ui.documents() : QString{};
    require(!request.originalSaves || !documents.isEmpty(), "Documents location unavailable");
    return QtConcurrent::run([dir = resourceDirectory, layout, request, documents, budget = ui.verifyBytes] {
        Resolved result;
        if (request.protectConfigs || request.originalSaves)
            result.originals = std::make_shared<OriginalInputs>(layout, request.lease, request.protectConfigs, documents);
        if (request.screenshots) result.screenshots = std::make_shared<ScreenGuard>(layout, request.target);
        if (!request.calibration.isEmpty() || !request.plugins.isEmpty()) result.registry = Registry::load(dir);
        if (!request.calibration.isEmpty()) result.calibration = Calibration::read(*result.registry, request.calibration);
        if (!request.plugins.isEmpty())
            result.plugins = std::make_shared<StagedPlugins>(layout, *result.registry, request.plugins, budget);
        return result;
    }).then(this, [this, ticket, change](const Resolved& inputs) {
        ticket->registry = inputs.registry;
        ticket->profile.screenshots = inputs.screenshots;
        ticket->profile.calibration = inputs.calibration;
        ticket->plugins = inputs.plugins;
        ticket->originals = inputs.originals;
        if (ticket->plugins) ticket->plugins->pin(ticket->request.pins, capacity);
        return createCopy(ticket, change);
    }).unwrap();
}

Future Service::createCopy(const Ticket& ticket, const Change& change) {
    check(ticket, change);
    const auto& layout = ticket->before;
    const auto& lease = ticket->request.lease;
    require(layout.sameHost(ui.sample()), "Original MO2 state changed before preparation");
    if (!ticket->request.devbench.isEmpty())
        pinDevbench(ticket->request.pins, ticket->request.devbench, capacity);
    change.record->stage("createTestProfile");
    const auto& selected = ticket->request.selection;
    if (selected)
        require(sourceOrder(layout, lease.source, messages) == ticket->request.order, "Stale source order");
    ticket->profile.activationHand = ticket->request.activationHand;
    ticket->profile.create(layout, lease, ticket->request.order, selected, selected ? ui.primary() : QStringList{});
    if (!ticket->request.devbench.isEmpty())
        ticket->profile.prepareSaves(layout, ticket->request.devbench);
    auto activate = [this, ticket, change]() -> Future {
        check(ticket, change);
        const auto& layout = ticket->before;
        require(layout.sameHost(ui.sample()) && ticket->originalOrder == ui.order(),
                "Source session changed before activation");
        ticket->profile.checkOriginal(layout);
        if (ticket->plugins) ticket->plugins->publish();
        ui.suspend(ticket->passive, layout);
        ui.registration(ticket->profile.name, true, change.messages);
        ticket->registered = true;
        change.record->stage("selectTestProfile");
        ui.select(change, ticket->profile.name);
        return settled().then(this, [this, ticket, change](bool idle) {
            require(idle, "MO2 did not settle on the test profile");
            return inspectNow(ticket, change, true);
        }).unwrap();
    };
    auto stage = [this, ticket, change, activate]() -> Future {
        if (!ticket->plugins) return activate();
        check(ticket, change);
        change.record->stage("captureOriginalProviders");
        return mappings(ui.verify, ticket->before, ticket->plugins->paths(), &change)
            .then(this, [this, ticket, change](const QJsonArray& rows) {
                check(ticket, change);
                require(ticket->before.sameHost(ui.sample()) && ticket->originalOrder == ui.order(),
                        "Original session changed before staging");
                ticket->originalMappings = rows;
                change.record->stage("stageRegisteredPlugins");
                return QtConcurrent::run([plugins = ticket->plugins, registry = *ticket->registry] {
                    registry.recheck();
                    plugins->prepare();
                    registry.recheck();
                });
            }).unwrap().then(this, activate).unwrap();
    };
    if (!ticket->request.fixture) return stage();
    change.record->stage("stageSaveFixture");
    return QtConcurrent::run([profile = ticket->profile, layout, spec = *ticket->request.fixture]() mutable {
        profile.stageFixture(layout, spec);
        return profile;
    }).then(this, [ticket, stage](const TestProfile& staged) {
        ticket->profile = staged;
        return stage();
    }).unwrap();
}

Future Service::restore(const Ticket& ticket, const Change& change) {
    // A valid lease identifies the owner, not the outcome of third-party
    // onFinishedRun callbacks. Always read the physical deployment again.
    if (ticket->profile.ownedSaves && ticket->profile.ownedSaves->pending())
        return done(blocked(ticket, "Checkpoint the last launch before restoring", false));
    const auto& saves = ticket->profile.ownedSaves;
    if (!OwnedSaves::matchesReceipt(saves ? saves->receipt() : QJsonObject{}, change.args.value("saveReceipt")))
        return done(blocked(ticket, "Expected client receipt for exactly the nonempty final save checkpoint", false));
    if (!ticket->confirmed) return release(ticket, change, {});
    change.record->stage("checkDeploymentRestored");
    auto audit = QtConcurrent::run([layout = ticket->prepared, lease = ticket->request.lease, proof = ticket->proof,
                                    calibration = ticket->profile.calibration, screenshots = ticket->profile.screenshots,
                                    originals = ticket->originals, list = ticket->registered ? ticket->pluginList : std::nullopt] {
        checkReturned(layout, lease, proof);
        if (list) list->verify();
        if (originals) originals->verify(nullptr);
        // Selecting the donor while a temporary output mod still exists
        // lets MO2 append it to the donor's order. Refuse before switching.
        if (layout.managers.value(Watchdog) == true)
            for (const auto& path : watchdogNames(layout))
                require(!folder(path), "Temporary File Watchdog output needs recovery before profile return");
        if (calibration) calibration->checkSource();
        if (screenshots) screenshots->checkFiles(false);
    }).then(this, [this, ticket, change] {
        check(ticket, change);
        return release(ticket, change, {});
    }).unwrap();
    return recover(audit, this, [this, ticket](const QString& why) {
        ticket->fault = why;
        auto result = blocked(ticket, why, true);
        result.insert("failed", true);
        return done(result);
    });
}

Future Service::release(const Ticket& ticket, const Change& change, const QString& failure) {
    auto retain = [this, ticket, failure](const QString& why) {
        ticket->fault = failure.isEmpty() ? why : failure + " / " + why;
        auto out = blocked(ticket, ticket->fault, true);
        out.insert("failed", true);
        return done(out);
    };
    try {
        change.check();
        const auto& profile = ticket->profile;
        if (!failure.isEmpty() && !profile.exists() && ticket->passive.changed.isEmpty()) {
            current.reset();
            return done(blocked(ticket, failure, false));
        }
        check(ticket, change);
        const auto observed = ui.sample();
        require(observed.profiles == ticket->before.profiles && observed.game == ticket->before.game &&
                (observed.profile == profile.name || observed.profile == profile.original),
                "Cannot identify managed profile for restoration");
        // Remove only the copies owned by this lease. Selecting the
        // original profile afterwards lets MO2 rebuild its VFS mapping.
        const bool staged = !ticket->originalMappings.isEmpty();
        auto removed = QtFuture::makeReadyValueFuture(true);
        if (staged) {
            require(observed.overwrite == ticket->before.overwrite, "Overwrite location changed");
            change.record->stage("removeRegisteredPlugins");
            removed = QtConcurrent::run([plugins = ticket->plugins] {
                plugins->discard();
                return true;
            });
        }
        auto returned = removed.then(this, [this, ticket, change, observed, failure](bool) {
            check(ticket, change);
            require(observed.sameHost(ui.sample()), "MO2 changed while returning plugins");
            change.record->stage(failure.isEmpty() ? "restoreProfile" : "rollbackProfile");
            if (observed.profile == ticket->profile.name) ui.select(change, ticket->profile.original);
            return settled();
        }).unwrap().then(this, [this, ticket, change, staged](bool idle) -> QFuture<QJsonArray> {
            require(idle, "MO2 did not settle on the original profile");
            check(ticket, change);
            auto& profile = ticket->profile;
            const auto currentHost = ui.sample();
            require(currentHost.profile == ticket->before.profile && currentHost.profiles == ticket->before.profiles,
                    "Original MO2 profile not restored");
            ui.resume(ticket->passive);
            profile.checkOriginal(currentHost);
            if (ticket->registered) {
                ui.registration(profile.name, false, change.messages);
                ticket->registered = false;
            }
            if (!staged) return QtFuture::makeReadyValueFuture(QJsonArray{});
            change.record->stage("checkOriginalProviders");
            return mappings(ui.verify, currentHost, ticket->plugins->paths(), &change);
        }).unwrap();
        struct Claims {
            SaveFixture::Claim fixture;
            OwnedSaves::Claim saves;
        };
        auto claims = returned.then(this, [this, ticket, change, staged](const QJsonArray& rows) -> QFuture<Claims> {
            check(ticket, change);
            if (staged) {
                require(rows == ticket->originalMappings, "Original VFS providers have not returned");
                ticket->plugins->verifyReturn();
            }
            auto& profile = ticket->profile;
            if (!profile.fixture && !profile.ownedSaves && !ticket->originals) return QtFuture::makeReadyValueFuture(Claims{});
            change.record->stage("verifySaveReturn");
            return QtConcurrent::run([pair = profile.fixture, saves = profile.ownedSaves,
                                      originals = ticket->originals, receipt = change.args.value("saveReceipt")] {
                Claims result;
                if (originals) originals->verify(nullptr, true);
                if (pair) result.fixture = pair->claim();
                if (saves) result.saves = saves->claim(receipt);
                return result;
            });
        }).unwrap();
        auto finish = claims.then(this, [this, ticket, change, failure](const Claims& claim) {
            check(ticket, change);
            const auto currentHost = ui.sample();
            require(currentHost.sameHost(ticket->before) && ticket->originalOrder == ui.order(),
                    "Original MO2 state changed before profile removal");
            auto& profile = ticket->profile;
            profile.checkOriginal(currentHost);
            // A previous attempt may already have retired one owned directory.
            // The lease keeps its original directory IDs across this retry.
            auto receipt = ticket->confirmed
                ? ticket->checks.value("profile").toObject() : profile.receipt();
            profile.discard(currentHost, claim.fixture, claim.saves);
            if (profile.ownedSaves) receipt.insert("ownedSaves", profile.ownedSaves->receipt(true));
            require(ticket->before.sameHost(ui.sample()) && ticket->originalOrder == ui.order(),
                    "Original MO2 state or active order not restored");
            profile.checkOriginal(currentHost);
            if (!failure.isEmpty()) {
                current.reset();
                return blocked(ticket, failure, false);
            }
            if (profile.screenshots) {
                profile.screenshots->release();
                receipt.insert("screenshots", profile.screenshots->receipt(true));
            }
            QJsonObject evidence{{"profileRestored", true}, {"profile", receipt},
                                 {"settingsRestored", true}, {"deploymentRestored", true}};
            if (ticket->confirmed && ticket->plugins)
                evidence.insert("stagedPlugins", ticket->plugins->receipt(true));
            if (ticket->originals) {
                ticket->originals->release();
                ticket->originals->describe(evidence, true, bool(profile.ownedSaves));
            }
            last = status(ticket, "restored", evidence);
            current.reset();
            return last;
        });
        return recover(finish, this, retain);
    } catch (...) { return retain(reason()); }
}

Future Service::apply(const Change& change) {
    if (const auto danger = change.danger(); !danger.isEmpty()) return done(danger);
    change.requireProfile(ui.profile());
    const bool creating = change.route == "/environment/prepare";
    if (inspecting || returning() || (creating && current)) return done(blocked(current, "Environment is reserved", bool(current)));
    try {
        const auto options = parse(change, capacity);
        if (change.route == "/environment/checkpoint") {
            require(current && current->request.lease.id == options.lease.id, "Expected current environment lease");
            return checkpoint(current, change, options);
        }
        if (!creating) {
            if (!current && last.value("leaseId") == options.lease.id && last.value("profile") == change.profile) {
                const auto profile = last.value("evidence").toObject().value("profile").toObject();
                require(OwnedSaves::matchesReceipt(profile.value("ownedSaves").toObject(), change.args.value("saveReceipt")),
                        "Client receipt differs from the restored lease");
                return done(last);
            }
            require(current && current->request.lease.id == options.lease.id, "Lease does not own this environment");
            return restore(current, change);
        }
        require(!retired.contains(options.lease.id), "Lease identifier already used");
        auto ticket = std::make_shared<Assignment>();
        ticket->request = options;
        ticket->before = ui.sample();
        ticket->originalOrder = ui.order();
        ticket->profile.name = options.target;
        current = ticket;
        retired.insert(options.lease.id);
        auto rollback = [this, ticket, change](const QString& why) { return release(ticket, change, why); };
        try { return recover(prepare(ticket, change), this, rollback); }
        catch (...) { return rollback(reason()); }
    } catch (...) { return done(blocked({}, reason(), false)); }
}

bool Service::activeLaunch(const QString& lease, const QString& profile, const QString& record) const {
    return current && current->confirmed && current->fault.isEmpty() && current->launch &&
           current->request.lease.id == lease && current->profile.name == profile &&
           ui.profile() == profile && current->launch->records(record);
}

bool Service::returning() const { return sorting || (current && current->launch); }

struct Service::Sorting {
    std::shared_ptr<watchdog::Files> files;
    std::shared_ptr<process::Launch> launch;
    QPointer<QMainWindow> main;
    std::function<bool()> unchanged;
    Ticket ticket;
    int stable = 0;
    QDeadlineTimer deadline{QDeadlineTimer::Forever};
};

void Service::sortAfterExit(std::shared_ptr<watchdog::Files> files, const std::shared_ptr<process::Launch>& launch,
                            QMainWindow* main, std::function<bool()> unchanged) {
    auto job = std::make_shared<Sorting>(Sorting{files, launch, main, std::move(unchanged), current});
    sorting = job;
    QJsonObject receipt{{"schema", watchdog::Schema}, {"state", "pending"}, {"profile", files->host.profile},
                        {"verified", false}};
    launch->recordSort(receipt);
    if (current) current->sortReceipt = receipt;
    QTimer::singleShot(250, this, [this, job] { watch(job); });
}

void Service::sorted(const std::shared_ptr<Sorting>& job, QJsonObject result, const QString& error) {
    if (sorting != job) return;
    if (!error.isEmpty()) {
        result.insert("state", "blocked");
        result.insert("verified", false);
        result.insert("reason", error);
        result.insert("recoveryRequired", true);
        if (!job->files->recoveryDirectory().isEmpty())
            result.insert("recoveryDirectory", job->files->recoveryDirectory());
        if (job->ticket) {
            job->ticket->fault = error;
            job->ticket->deployment.reset();
            job->ticket->launch.reset();
        }
    }
    result.insert("schema", watchdog::Schema);
    result.insert("profile", job->files->host.profile);
    job->launch->recordSort(result);
    if (job->ticket) job->ticket->sortReceipt = result;
    sorting.reset();
}

void Service::watch(const std::shared_ptr<Sorting>& job) {
    if (sorting != job) return;
    try {
        require(job->main && job->ticket == current && job->unchanged(), "File Watchdog launch context changed");
        const auto end = job->launch->confirmedExit();
        require(end >= 0, "Cannot verify the File Watchdog process family");
        if (!end) job->deadline = QDeadlineTimer(QDeadlineTimer::Forever);
        else if (job->deadline.isForever()) job->deadline.setRemainingTime(15000);
        if (end && ui.idle()) ++job->stable;
        else job->stable = 0;
        require(!job->deadline.hasExpired(), "MO2 did not settle after File Watchdog launch");
        if (job->stable >= 4) {
            auto hold = ui.mutations.acquire("fileWatchdogSort", boot);
            if (hold && job->launch->confirmedExit(true) == end) {
                auto check = [this, job, hold, end] {
                    require(job->main && job == sorting && current == job->ticket && job->unchanged() &&
                            ui.mutations.active(hold, boot) && job->launch->confirmedExit() == end &&
                            job->files->host.sameHost(ui.sample()), "File Watchdog session changed");
                };
                check();
                auto inputs = QtConcurrent::run([job, end] {
                    return job->files->collect(job->launch->root.identity.born, end);
                });
                (void)inputs.then(this, [this, job, check](QFuture<bool> result) {
                    try {
                        const bool needed = result.result();
                        check();
                        require(ui.idle(), "Host became busy during File Watchdog scan");
                        if (!needed) {
                            job->files->confirmDrained();
                            sorted(job, {{"state","noOutput"}, {"verified",true}, {"stagingFiles",0}, {"overwriteFiles",0}});
                            return;
                        }
                        const auto receipt = watchdog::invoke(job->main, *job->files, check);
                        // FW asks MO2 to rebuild the VFS after its dialog
                        // closes. Keep the same reservation through that
                        // refresh, including for an otherwise passive lease.
                        (void)settled().then(this, [this, job, check, receipt](bool idle) {
                            try {
                                require(idle && job->unchanged() && ui.profile() == job->files->host.profile,
                                        "MO2 did not settle after File Watchdog refresh");
                                if (job->ticket) check();
                                job->files->confirmDrained();
                                sorted(job, receipt);
                            } catch (...) { sorted(job, receipt, reason()); }
                        });
                    } catch (...) { sorted(job, {}, reason()); }
                });
                return;
            }
        }
        QTimer::singleShot(250, this, [this, job] { watch(job); });
    } catch (...) { sorted(job, {}, reason()); }
}

void Service::noteDispatch(const Change& change, const std::shared_ptr<process::Launch>& launch) noexcept {
    auto ticket = current;
    if (!ticket || !ticket->confirmed || change.args.value("leaseId") != ticket->request.lease.id) return;
    ticket->launchOperation = change.args.value("operationId").toString();
    ticket->profile.noteDispatch();
    if (ticket->profile.ownedSaves)
        ticket->profile.ownedSaves->dispatched(ticket->launchOperation);
    const bool deployed = !ticket->proof.winners.isEmpty();
    // Also observe passive launches. Skyrim can rewrite the private list
    // even when there are no root files or staged settings to return.
    if (!launch && !deployed && !(ticket->plugins && ticket->plugins->hasDevBench())) return;
    try {
        require(launch && launch->root.identity.known() && key(launch->root.identity.path) == key(ticket->proof.loader),
                "Cannot prove ownership of the environment launch");
        if (deployed) ticket->deployment = captureDeployment(ticket->prepared, ticket->proof);
        ticket->launch = launch;
        QTimer::singleShot(250, this, [this, ticket] { follow(ticket, 0); });
    } catch (...) {
        ticket->fault = reason();
        ticket->deployment.reset();
        ticket->launch.reset();
    }
}

void Service::follow(const Ticket& ticket, int stable) {
    if (ticket != current || !ticket->launch) return;
    try {
        const auto end = ticket->launch->confirmedExit();
        require(end >= 0, "Process status lost before deployment return");
        if (!sorting && end && ui.idle()) {
            if (++stable >= 4) {
                auto hold = ui.mutations.acquire("environmentFinish", boot);
                if (hold && ticket->launch->confirmedExit(true) == end) {
                    finish(ticket, hold);
                    return;
                }
            }
        } else stable = 0;
        QTimer::singleShot(250, this, [this, ticket, stable] { follow(ticket, stable); });
    } catch (...) {
        ticket->fault = reason();
        ticket->deployment.reset();
        ticket->launch.reset();
    }
}

void Service::finish(const Ticket& ticket, const MutationGate::Hold& hold) {
    auto ensure = [this, ticket, hold] {
        require(current == ticket && ui.mutations.active(hold, boot) && ui.idle() &&
                ticket->prepared.sameHost(ui.sample()) && ui.order() == ticket->order, "MO2 changed during deployment return");
        ticket->profile.verify(ticket->prepared, ticket->request.lease, false);
    };
    ensure();
    // MO2 2.5.2 does not call onFinishedRun for an asynchronous
    // startApplication. Avoid a broad Clear or an unbounded wait on Qt.
    const auto layout = ticket->prepared;
    const auto lease = ticket->request.lease;
    const auto proof = ticket->proof;
    const auto game = ticket->launch->exitedGame();
    const auto list = ticket->pluginList;
    auto work = QtConcurrent::run([layout, lease, proof, receipt = ticket->deployment] {
        if (!receipt) return std::shared_ptr<ReturnPlan>{};
        checkProviders(layout, lease, proof);
        return std::make_shared<ReturnPlan>(layout, lease, proof, *receipt);
    }).then(this, [ensure, layout, lease, proof, game, list, plugins = ticket->plugins,
                   registry = ticket->registry](const std::shared_ptr<ReturnPlan>& plan) {
        ensure();
        if (plan) plan->commit();
        return QtConcurrent::run([layout, lease, proof, game, list, plugins, registry] {
            checkReturned(layout, lease, proof);
            if (plugins && plugins->hasDevBench()) {
                registry->recheck();
                plugins->returnDevBench(game.born, game.exited);
            }
            require(list.has_value(), "Missing launch plugin list");
            return list->returnAfterExit(game.born, game.exited);
        });
    }).unwrap().then(this, [ensure, ticket](const QString& digest) {
        ensure();
        ticket->gameListDigest = digest;
        return QJsonObject{};
    });
    auto cleanup = [ticket, hold](const QString& error) {
        ticket->fault = error;
        ticket->deployment.reset();
        ticket->launch.reset();
    };
    auto result = recover(work, this, [cleanup](const QString& error) {
        cleanup(error);
        return done(QJsonObject{{"failed", true}});
    });
    (void)result.then(this, [cleanup](const QJsonObject& result) {
        if (result.isEmpty()) cleanup({});
    });
}

Future Service::authorize(const Change& change, const QJsonObject& request) {
    const auto ticket = current;
    if (!ticket || change.args.value("leaseId") != ticket->request.lease.id ||
        change.args.value("expectedInstance") != instance || change.args.value("expectedServerBootId") != boot ||
        change.args.value("expectedProfile") != ticket->profile.name || change.args.value("operationId").toString().isEmpty() ||
        request.value("binary") != "SKSE" || !request.value("args").toArray().isEmpty() ||
        !request.value("cwd").toString().isEmpty())
        return done(blocked({}, "Expected a bound SKSE launch for the active environment", false));
    if (inspecting || returning() || !ticket->confirmed || !ticket->fault.isEmpty())
        return done(blocked(ticket, "Environment is unavailable for launch", true));
    auto fail = [this, ticket](const QString& why) { return done(blocked(ticket, why, true)); };
    try {
        if (const auto& saves = ticket->profile.ownedSaves)
            saves->requireLaunch(change.args.value("operationId").toString(), change.args.value("callerRunId").toString());
        auto ready = inspectNow(ticket, change, false).then(this, [this, ticket, change](QJsonObject row) {
            check(ticket, change);
            if (row.value("ready") == true)
                ticket->pluginList = ticket->profile.pinPlugins(ticket->proof);
            return row;
        });
        return recover(ready, this, fail);
    }
    catch (...) { return fail(reason()); }
}

// Save discovery and the physical marker check are read-only, including
// while the game owns MO2. Neither grants a launch nor confirms a save.
QJsonObject Service::waiting(const Ticket& ticket, const QJsonObject& observation) const {
    if (!ticket->fault.isEmpty() || ui.profile() != ticket->profile.name)
        return blocked(ticket, "The save lease needs recovery", true);
    const bool running = ticket->launch ? ticket->launch->active() == true :
                         (!sorting || sorting->deadline.isForever()) && !ui.idle();
    const bool restoring = !running && returning();
    const auto phase = running ? "running" : restoring ? "restoring" : "awaitingCheckpoint";
    auto saves = observation.isEmpty() ? ticket->profile.ownedSaves->receipt() : observation;
    if (observation.isEmpty()) saves.insert("probeVerified", false);
    auto out = status(ticket, phase, {{"profile", QJsonObject{{"ownedSaves", saves}}}});
    out.insert("reason", restoring ? "deploymentReturnPending" : "saveCheckpointPending");
    return out;
}

Future Service::candidates(const QJsonObject& query) {
    const auto ticket = current;
    require(ticket && ticket->confirmed && !inspecting && !query.contains("resources") && !query.contains("sourceProfile") &&
            query.value("saves") == ticket->request.lease.id && ticket->profile.ownedSaves &&
            ticket->profile.ownedSaves->pending() && ui.profile() == ticket->profile.name &&
            query.value("launchOperationId") == ticket->profile.ownedSaves->operation(),
            "Expected a live save lease and its latest launch operation");
    if (!ticket->fault.isEmpty()) return done(blocked(ticket, ticket->fault, true));
    const auto saves = ticket->profile.ownedSaves;
    inspecting = true;
    auto fail = [this, ticket](const QString& why) {
        inspecting = false;
        return done(blocked(ticket, why, true));
    };
    try {
        auto result = QtConcurrent::run([saves] { return saves->candidates(); })
            .then(this, [this, ticket, saves](const QJsonObject& row) {
                inspecting = false;
                require(ticket == current && ticket->profile.ownedSaves == saves && saves->pending(),
                        "Save launch changed during observation");
                return waiting(ticket, row);
            });
        return recover(result, this, fail);
    } catch (...) { return fail(reason()); }
}

Future Service::checkpoint(const Ticket& ticket, const Change& change, const Options& request) {
    check(ticket, change);
    const auto pending = ticket->profile.ownedSaves;
    require(pending && ticket->confirmed && ui.profile() == ticket->profile.name && ticket->fault.isEmpty() &&
            pending->pending() && pending->operation() == request.launch, "Expected the last owned launch after exit");
    change.record->stage("verifyOwnedSavePairs");
    const auto previous = ticket->checks;
    auto fail = [this, ticket, previous, pending](const QString& why) {
        ticket->profile.ownedSaves = pending;
        ticket->checks = previous;
        return done(blocked(ticket, why, false));
    };
    try {
        auto verified = QtConcurrent::run([pending, launch = request.launch, pairs = request.pairs] {
            return pending->checkpoint(launch, pairs);
        }).then(this, [this, ticket, change, pending](const std::shared_ptr<OwnedSaves>& next) {
            check(ticket, change);
            require(ticket->profile.ownedSaves == pending, "Save checkpoint changed");
            ticket->profile.ownedSaves = next;
            return inspectNow(ticket, change, false);
        }).unwrap();
        return recover(verified, this, fail);
    } catch (...) { return fail(reason()); }
}

Future Service::read(const QJsonObject& query) {
    if (query.contains("checkProbe")) {
        const auto ticket = current;
        require(query.size() == 5 && query.value("checkProbe") == "1" &&
                ticket && ticket->confirmed && !inspecting && ticket->fault.isEmpty() &&
                ticket->request.originalSaves && ticket->originals && ticket->profile.ownedSaves &&
                query.value("leaseId") == ticket->request.lease.id && query.value("expectedInstance") == instance &&
                query.value("expectedServerBootId") == boot && query.value("expectedProfile") == ticket->profile.name &&
                ui.profile() == ticket->profile.name && ui.mutations.readable().has_value(),
                "Expected the bound save probe, instance, boot and selected profile");
        const auto& owned = *ticket->profile.ownedSaves;
        ticket->originals->checkProbe(owned);
        return done({{"schema", Schema}, {"instanceId", instance}, {"serverBootId", boot},
                     {"profile", ticket->profile.name}, {"leaseId", ticket->request.lease.id},
                     {"marker", owned.probeMarker()}, {"physicalProbeAbsent", true}});
    }
    const bool provider = query.contains("devbench");
    require(!provider || (query.value("devbench") == "1" && query.contains("sourceProfile") &&
            !query.contains("saves") && !query.contains("launchOperationId")), "Expected a single source with devbench=1");
    if (query.contains("saves") || query.contains("launchOperationId")) return candidates(query);
    const bool resources = query.contains("resources");
    if (resources || query.contains("sourceProfile")) {
        require(!resources || query.value("resources") == "1", "Expected resources=1");
        const auto source = query.value("sourceProfile").toString();
        require(!query.contains("sourceProfile") || (research::validPart(source) && source.trimmed() == source),
                "Expected one source profile name");
        require(!reserved() && ui.idle(), "Environment unavailable for a new preparation");
        const auto layout = ui.sample();
        auto result = !last.isEmpty() && last.value("profile") == layout.profile
                    ? last : status({}, "idle");
        return QtConcurrent::run([layout, source, primary = ui.primary(), messages = messages, result,
                                  resources, provider, dir = resourceDirectory]() mutable {
            if (resources) result.insert("resources", Registry::inventory(dir));
            if (source.isEmpty()) return result;
            QJsonObject devbench;
            const auto hashes = sourceOrder(layout, source, messages, provider ? &devbench : nullptr);
            QJsonObject details{{"profile", source}, {"orderSha256", hashes},
                                {"primaryPlugins", QJsonArray::fromStringList(primary)}};
            if (provider) details.insert("devbench", devbench);
            result.insert("sourceOrder", details);
            return result;
        });
    }
    if (!current && sorting) {
        auto row = status({}, "restoring");
        row.insert("reason", "deploymentReturnPending");
        return done(row);
    }
    if (!current) {
        if (!last.isEmpty() && last.value("profile") == ui.profile()) return done(last);
        return done(status({}, "idle"));
    }
    const auto ticket = current;
    if (ticket->profile.ownedSaves && ticket->profile.ownedSaves->pending()) return done(waiting(ticket));
    if (ticket->launch && ticket->launch->active() == true) return done(status(ticket, "running"));
    if (returning()) {
        auto out = status(ticket, "restoring");
        out.insert("reason", "deploymentReturnPending");
        return done(out);
    }
    if (!ticket->fault.isEmpty()) return done(blocked(ticket, ticket->fault, true));
    if (inspecting) return done(blocked(ticket, "Environment recheck in progress", false));
    inspecting = true;
    auto failed = [this, ticket](const QString& why) {
        inspecting = false;
        return done(blocked(ticket, why, true));
    };
    try {
        auto future = inspectNow(ticket, {}, false).then(this, [this](const QJsonObject& row) {
            inspecting = false;
            return row;
        });
        return recover(future, this, failed);
    } catch (...) { return failed(reason()); }
}
}
