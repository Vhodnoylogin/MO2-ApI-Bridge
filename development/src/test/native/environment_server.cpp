// Exercise Session, Operations and the production environment state machine
// without a manager. Only explicit model modes start two compiled test probes.
// Neither the program paths nor arguments can be supplied by an HTTP caller.
#include "environment_service.h"
#include "skyrim_executables.h"
#include "download_channel.h"
#include "download_state.h"
#include <QMutex>
#include <QTimer>
#include "launch_registry.h"
#include "request_values.h"
#include <QProcess>
#include <windows.h>
#include "session.h"
#include "host_config.h"
#include "mod_observation.h"
#include "text.h"
#include <QCoreApplication>
#include <QDir>
#include <QFile>
#include <QFileInfo>
#include <QJsonDocument>
#include <QTemporaryDir>
#include <QThread>
#include <iostream>
#include <optional>

using namespace bridge;
using namespace bridge::environment;
namespace {
void put(const QString& path, const QByteArray& data) {
    QFile file(path);
    require(file.open(QIODevice::WriteOnly | QIODevice::NewOnly) && file.write(data) == data.size(), "Seed failed");
}

// Only the source of the counts is synthetic. Bind the real download
// channel to the fixture PID and lifetime, never to a manager installation.
class ModelDownloads {
    DownloadChannel channel;
    DownloadState state;
    QMutex lock;
    QTimer timer;

    void refresh(bool active) {
        QMutexLocker guard(&lock);
        const auto now = channel.now();
        state.update({.active = active ? 1 : 0}, now);
        channel.publish(state.snapshot(now));
    }
public:
    ModelDownloads(const SessionOptions& options, const QString& marker)
        : channel(options.instance, options.boot) {
        const auto tick = [this, marker] { refresh(QFile::exists(marker)); };
        QObject::connect(&timer, &QTimer::timeout, &timer, tick);
        tick();
        timer.start(250);
    }

    QJsonObject snapshot() {
        QMutexLocker guard(&lock);
        if (!channel.birth()) return DownloadState().snapshot(channel.now());
        return channel.identify(state.snapshot(channel.now()));
    }
};

struct Model {
    Layout layout;
    QString temporary;
    QJsonObject selectedOrder;
    explicit Model(const QString& root, bool vr, bool isolated) {
        auto& h = layout;
        h.instance = identifier();
        h.boot = identifier();
        h.gameId = vr ? "SkyrimVR" : "SkyrimSE";
        h.profile = "Original";
        h.profiles = join(root, "profiles");
        h.mods = join(root, "mods");
        h.overwrite = join(root, "overwrite");
        h.plugins = join(root, "plugins");
        h.game = join(root, "game");
        h.hostExe = join(root, "manager.fixture");
        for (const auto& folder : {h.game, h.mods, h.profiles, h.plugins, h.overwrite})
            require(QDir().mkpath(folder), "Directory not created");
        put(h.hostExe, "inert");
        const auto& images = vr ? skyrim::VR : skyrim::SE;
        put(join(h.game, images.game), "inert");
        h.loaderName = isolated ? "bridge-loader-probe.exe" : images.loader;
        const auto loader = join(h.game, h.loaderName);
        put(loader, "inert");
        if (vr) put(join(h.game, "openvr_api.dll"), "test-hardware");
        h.menu.game = h.game;
        h.menu.instance = join(root, "ModOrganizer.ini");
        h.menu.menu = QStringList{"SKSE"};
        put(h.menu.instance, "[customExecutables]\nsize=1\n1\\title=SKSE\n1\\binary=" +
            QDir::fromNativeSeparators(loader).toUtf8() + "\n1\\workingDirectory=" +
            QDir::fromNativeSeparators(h.game).toUtf8() + "\n");
        for (const auto& name : {h.profile, QString("Фикстура исходная")}) {
            const auto folder = join(h.profiles, name);
            require(QDir().mkpath(join(folder, "saves")), "Cannot seed donor");
            for (const auto* item : {"modlist.txt", "plugins.txt", "loadorder.txt"})
                put(join(folder, item), "# fixture\r\n");
        }
        const auto subset = join(h.profiles, "Выбор SE + α");
        require(QDir().mkpath(join(subset, "saves")), "Cannot seed selection");
        put(join(subset, "modlist.txt"), "\xef\xbb\xbf# header\r\n+Лишний\n+Группа_separator\r\n+Выбрано\n"
            "*DLC: Dawnguard\r\n; visible comment\r\n-Неактивный\n+Основа");
        put(join(subset, "plugins.txt"), "# test\r\n*Base.esm\r\n*Auxiliary.esp\n*Use.esp\nInactive.esl\n");
        put(join(subset, "loadorder.txt"), "Skyrim.esm\nUpdate.esm\r\nBase.esm\r\nAuxiliary.esp\nUse.esp\nInactive.esl\n");
        put(join(subset, "saves/Trial.ess"), "test-ess");
        put(join(subset, "saves/Trial.skse"), "test-skse");
        for (const auto* name : {"Лишний", "Выбрано", "Неактивный", "Основа"})
            require(QDir().mkdir(join(h.mods, name)), "Cannot seed mod");
        const auto donor = join(h.profiles, "Фикстура исходная/saves");
        put(join(donor, "Trial.ess"), "test-ess");
        put(join(donor, "Trial.skse"), "test-skse");
        put(join(donor, "Sibling.ess"), "do not copy");
    }

    Layout capture() const {
        auto current = layout;
        // Optional data-only manager checks. Opening an archive cannot activate
        // a plugin in this fixture. Only report the expected adapter flags.
        for (const auto& mod : {QPair{Builder, "rootbuilder"}, QPair{Dna, "root_dna"},
                                QPair{Watchdog, "file_watchdog"}}) {
            if (QFile::exists(join(current.plugins, QString::fromLatin1(mod.second) + "/__init__.py")))
                current.managers.insert(mod.first, true);
        }
        if (current.managers.value(Builder) == true)
            current.managers.insert("settings", QJsonObject{
                {"copyfiles","**"}, {"linkfiles",""}, {"usvfsfiles",""}, {"migrated",true},
                {"autobuild",current.gameId == "SkyrimVR"}, {"redirect",false},
                {"backup",true}, {"cache",true}, {"hash",true},
                {"exclusions","Data,Data Files,Morrowind.ini,Saves"}});
        current.enabled = active(current, current.profile);
        current.menu.profile = current.profile;
        current.menu.settings = join(profilePath(current, current.profile), "settings.ini");
        return current;
    }
    QJsonArray roster() const {
        if (const auto rows = optional(join(layout.plugins, "simulated-plugins.json")))
            return QJsonDocument::fromJson(*rows).array();
        return {QJsonArray{"Base.esm", true, 2, 2}, QJsonArray{"Inactive.esl", false, 3, -1},
                QJsonArray{"Skyrim.esm", true, 0, 0}, QJsonArray{"Update.esm", true, 1, 1},
                QJsonArray{"Use.esp", true, 4, 3}};
    }
    Adapter connect(MutationGate& mutations) {
        return {
            mutations,
            [this] { return layout.profile; },
            [this] { return layout.gameId == "SkyrimSE" ? QStringList{"skyrim.esm","update.esm"}
                                                       : QStringList{"Skyrim.esm","Update.esm","SkyrimVR.esm"}; },
            [this](bool includePlugins) {
                const auto forced = optional(join(layout.plugins, "simulated-active-mods.txt"));
                const auto names = forced ? activeMods(*forced) : active(layout, layout.profile);
                Activation state;
                state.mods = QStringList(names.crbegin(), names.crend());
                if (includePlugins) state.readPlugins(roster());
                return state;
            },
            [this] { return !QFile::exists(join(layout.game, "simulated-running")); },
            [this] { return capture(); },
            // Host order is read from the loaded lists. A writer normalizing
            // the on-disk representation must not mutate the in-memory order.
            [this] {
                const auto files = layout.profile == temporary ? selectedOrder : orderFiles(layout, layout.profile);
                return QJsonObject{{"modOrderSha256", files.value("modlist.txt")},
                                   {"pluginOrderSha256", inventory::orderDigest(roster())}};
            },
            [this](const QJsonObject& body, const Change* writer) {
                if (writer) writer->check();
                require(body.value("expectedInstance") == layout.instance &&
                        body.value("expectedServerBootId") == layout.boot &&
                        body.value("expectedProfile") == layout.profile, "Wrong VFS target");
                QJsonArray rows;
                for (const auto& value : body.value("paths").toArray()) {
                    const auto name = value.toString();
                    const auto none = QJsonValue::Null;
                    QJsonObject row{{"path", name}, {"status", "not-found"}, {"origins", QJsonArray{}},
                                    {"winner", none}, {"real", none}, {"archive", none}, {"sha256", none}};
                    const auto prior = join(layout.mods, "Основа/" + name);
                    const auto staged = join(layout.overwrite, name);
                    const bool hide = name.endsWith("Hidden.dll");
                    const bool hasNew = !hide && QFile::exists(staged);
                    const bool hasOld = QFile::exists(prior);
                    if (hasNew || hasOld) {
                        const auto path = hasNew ? staged : prior;
                        QJsonArray origins;
                        if (hasNew) origins.append("Overwrite");
                        if (hasOld) origins.append("Основа");
                        row.insert("status", "verified");
                        row.insert("origins", origins);
                        row.insert("winner", origins.first());
                        row.insert("real", path);
                        row.insert("sha256", research::sha256(readFile(path)));
                    }
                    if (name.endsWith("Unknown.dll")) row.insert("status", "native-unavailable");
                    if (name.endsWith("Contradiction.dll")) row.insert("winner", "unexpected");
                    rows.append(row);
                }
                return QtFuture::makeReadyValueFuture(QJsonObject{{"complete", true}, {"profile", layout.profile},
                                                                  {"files", rows}});
            },
            [](PassiveSettings&, const Layout&) {},
            [](PassiveSettings&) {},
            [this](const QString& name, bool add, const Catalog&) {
                require(add ? temporary.isEmpty() : temporary == name, "Registration ownership");
                temporary = add ? name : QString{};
            },
            [this](const Change& change, const QString& name) {
                change.check();
                require(name == "Original" || name == temporary, "Unexpected profile switch");
                selectedOrder = orderFiles(layout, name);
                layout.profile = name;
            },
            [this](const Layout& active) {
                require(active.profile == temporary && layout.profile == temporary && layout.gameId == "SkyrimSE",
                        "Cannot write outside the reduced SE profile");
                if (!QFile::exists(join(layout.plugins, "simulate-plugin-write"))) return;
                const auto folder = profilePath(layout, temporary);
                const auto write = [&](const QString& name, const QByteArray& contents) {
                    QFile file(join(folder, name));
                    require(file.open(QIODevice::WriteOnly | QIODevice::Truncate | QIODevice::ExistingOnly) &&
                            file.write(contents) == contents.size(), "Failed to save test order");
                };
                write("loadorder.txt", "Skyrim.esm\r\nUpdate.esm\r\nBase.esm\r\nUse.esp\r\nInactive.esl\r\n");
                write("plugins.txt", "*Base.esm\r\n*Use.esp\r\nInactive.esl\r\n");
            },
            1024, // deliberately small aggregate VFS byte budget
            [this] { return join(layout.plugins.section('\\', 0, -2), "Documents"); }
        };
    }
};
int run(QCoreApplication& app) {
    const auto args = app.arguments();
    std::string line;
    // Keep --model for explicit queue integration. The ordinary build must
    // never advertise a probe as a game loader to an unrelated live queue.
    const bool isolated = args.size() == 4 && args.at(3) == "--probe-model";
    const bool proof = isolated || (args.size() == 4 && args.at(3) == "--model");
    if ((!proof && args.size() != 3) || !std::getline(std::cin, line)) return 2;
    const auto input = QJsonDocument::fromJson(QByteArray::fromStdString(line)).object();
    QTemporaryDir work(QDir::currentPath() + "/env-session-XXXXXX");
    require(work.isValid(), "Missing staging directory");
    Model model(research::localPath(work.path()), args.at(2) == "vr", isolated);
    if (proof) model.layout.instance = profilesIdentity(model.layout.profiles);
    const auto helpers = research::localPath(app.applicationDirPath());
    const auto loader = join(model.layout.game, model.layout.loaderName);
    const auto child = join(model.layout.game, "bridge-probe.exe");
    const auto probe = join(helpers, "process_probe.exe"), descendant = join(helpers, "bridge-probe.exe");
    if (proof) {
        require(QFile::remove(loader) && QFile::copy(probe, loader) && QFile::copy(descendant, child),
                "Cannot seed private process probes");
    }
    SessionOptions options;
    options.version = bridge::NativeVersion;
    options.runtime = join(research::localPath(work.path()), "runtime/MO2ApIBridge");
    require(QDir().mkpath(options.runtime), "Cannot create registry directory");
    options.docs = work.filePath("plugins/mo2aibridge/API.md");
    options.build = research::sha256("environment host fixture");
    options.messages = Catalog(args.at(1));
    options.profiles = model.layout.profiles;
    options.instance = model.layout.instance;
    options.boot = model.layout.boot;
    options.directory = work.filePath("disabled");
    environment::capabilities(options, model.layout.gameId);
    Events events;
    MutationGate mutations;
    Service manager(model.connect(mutations), options, &app);
    Host host;
    environment::routes(host);
    process::Registry registry({}, &app);
    std::optional<ModelDownloads> downloads;
    if (proof) {
        downloads.emplace(options, work.filePath("simulated-download"));
        host.activity = [&] { return downloads->snapshot(); };
        host.changes.insert("/run", "run");
        host.queries.insert("/procs", http::Access::Full);
        options.capabilities.insert("environmentReservation", "manager-reservation/1");
        options.capabilities.insert("launchOperationEvidence", true);
        host.activeLaunch = [&](const QString& lease, const QString& profile, const QString& record) {
            return manager.activeLaunch(lease, profile, record);
        };
    }
    host.changes.insert("/test/authorize", "testAuthorize");
    host.changes.insert("/test/dispatch", "testDispatch");
    host.profile = [&] { return model.layout.profile; };
    host.roots = [&](const QString&) { return QJsonObject{{"profiles", options.profiles}}; };
    host.ping = [&] {
        const auto active = registry.active();
        QJsonObject row{{"profile", model.layout.profile}, {"game", model.layout.gameId},
                        {"environmentReserved", manager.reserved()}, {"programsActive", active},
                        {"dialogsActive", false}, {"ok", true}, {"busyKnown", true},
                        {"busy", active == true ? QJsonValue(QJsonObject{{"app","bridge-probe.exe"},
                                {"processScanComplete",true}}) : QJsonValue(QJsonValue::Null)}};
        if (host.activity) row.insert("downloadActivity", host.activity());
        return row;
    };
    host.read = [&](const QString& path, const QJsonObject& args) {
        if (proof && path == "/procs") return registry.read(options.boot, {}, host.ping().value("busy"));
        require(path == "/environment", "Unimplemented read");
        return manager.read(args);
    };
    host.write = [&](const Change& change) {
        if (proof && change.route == "/run") {
            const auto request = input::runRequest(change.args, options.messages, 1);
            require(change.danger().isEmpty() && request.value("wait") == false, "Expected explicit asynchronous test");
            return manager.authorize(change, request).then(&manager, [&, change, request](const QJsonObject& row) {
                if (row.value("ready") != true) return QtFuture::makeReadyValueFuture(row);
                change.requireProfile(model.layout.profile);
                const auto verify = [](const QString& file, const QString& expected) {
                    try { return readFile(file) == readFile(expected); }
                    catch (const std::exception& e) { throw std::invalid_argument(e.what()); }
                };
                if (!verify(loader, probe) || !verify(child, descendant))
                    throw std::invalid_argument("Test probes changed");
                auto* parent = new QProcess(&app);
                parent->setWorkingDirectory(model.layout.game);
                parent->setCreateProcessArgumentsModifier([](QProcess::CreateProcessArguments* args) {
                    args->flags |= CREATE_NO_WINDOW;
                });
                parent->start(loader, {"--fixture-launcher"});
                if (!parent->waitForStarted(3000)) throw std::invalid_argument(parent->errorString().toStdString());
                auto pin = process::Reference::accept(OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION | SYNCHRONIZE,
                                                                  FALSE, DWORD(parent->processId())));
                process::Target target("bridge-probe.exe", model.layout.game);
                target.images[target.game] = child;
                target.loader = QFileInfo(loader).fileName().toLower();
                target.images.insert(target.loader, loader);
                return registry.retain(change, request, std::move(target), std::move(pin),
                    [&](const auto& entry) { manager.noteDispatch(change, entry); });
            }).unwrap();
        }
        if (change.route == "/test/authorize")
            return manager.authorize(change, {{"binary", "SKSE"}});
        // Simulate an accepted launch without invoking a program, loading
        // an image or starting a process. No managed root is deployed here.
        if (change.route == "/test/dispatch")
            return manager.authorize(change, {{"binary", "SKSE"}}).then(&manager, [&, change](const QJsonObject& row) {
                if (row.value("ready") == true) manager.noteDispatch(change, {});
                return row;
            });
        return manager.apply(change);
    };
    http::Settings settings;
    settings.token = input.value("token").toString().toLatin1();
    settings.researchToken = input.value("read").toString().toLatin1();
    if (proof) settings.observerToken = input.value("observer").toString().toLatin1();
    Session service(options, host, mutations, events, &app);
    const auto port = service.start(settings, 0);
    require(port != 0, "Listener unavailable");
    std::cout << port << std::endl;
    auto* waiter = QThread::create([&] {
        std::string stop;
        std::getline(std::cin, stop);
        QMetaObject::invokeMethod(&app, &QCoreApplication::quit);
    });
    waiter->start();
    app.exec();
    service.stop();
    waiter->wait();
    delete waiter;
    require(!manager.owned() && model.temporary.isEmpty() && model.layout.profile == "Original",
            "Fixture lease was not released");
    return 0;
}
}
int main(int argc, char** argv) {
    QCoreApplication app(argc, argv);
    try { return run(app); }
    catch (const std::exception& error) { std::cerr << error.what() << '\n'; return 1; }
}
