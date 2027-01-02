#include "environment_host.h"
#include "skyrim_executables.h"
#include "host_signals.h"
#include "host_config.h"
#include "profile_actions.h"
#include "host_files.h"
#include "organizer_read.h"
#include "organizer_lists.h"
#include "order_documents.h"
#include <game_features/gameplugins.h>
#include <game_features/igamefeatures.h>
#include <imodinterface.h>
#include <ipluginlist.h>
#include "text.h"
#include <QApplication>
#include <QStandardPaths>
#include <QMainWindow>
#include <QDir>
#include <QRegularExpression>
#include <imoinfo.h>
#include <imodlist.h>
#include <iplugingame.h>

namespace bridge::environment {
namespace {
QJsonObject managers(MOBase::IOrganizer& host) {
    QJsonObject result;
    for (const auto* name : {Builder, Dna, Watchdog})
        result.insert(name, host.isPluginEnabled(QString::fromLatin1(name)));
    if (result.value(Builder).toBool()) {
        QJsonObject settings;
        for (const auto* name : {"autobuild","redirect","backup","cache","hash","migrated"})
            settings.insert(name, disk::settingBool(host.pluginSetting(Builder, name)));
        for (const auto* name : {"copyfiles","linkfiles","usvfsfiles","exclusions"}) {
            const auto value = host.pluginSetting(Builder, name);
            require(value.isValid() && value.typeId() == QMetaType::QString, "Unknown Root Builder string setting");
            settings.insert(name, value.toString());
        }
        result.insert("settings", settings);
    }
    return result;
}
bool validSha(const QJsonValue& value) {
    static const QRegularExpression sha(R"(\A[0-9a-fA-F]{64}\z)");
    return sha.match(value.toString()).hasMatch();
}
QJsonArray normalize(const QJsonValue& input, const Lease& lease, int limit) {
    require((input.isUndefined() || input.isArray()) && input.toArray().size() <= limit,
            "Invalid VFS pin array or path limit exceeded");
    QStringList forbidden;
    if (lease.virtualVr()) forbidden = {"SKSE/Plugins/OpenCompositeInput.dll", "Root/openvr_api.dll"};
    QSet<QString> seen;
    QJsonArray result;
    for (const auto& value : input.toArray()) {
        auto item = value.toObject();
        const auto path = item.value("path").toString().replace('\\','/');
        const auto name = research::folded(path);
        require(research::validMember(path) && path.toUtf8().size() <= 1024 && !seen.contains(name),
                "Invalid or duplicate Data-relative VFS path");
        if (item.value("absent") == true) require(item.size() == 2, "Extra fields on absence requirement");
        else {
            require(item.size() == 3 && validSha(item.value("sha256")) &&
                    !forbidden.contains(path, Qt::CaseInsensitive), "Expected an exact VFS provider and SHA-256");
            // The supplied path is an expectation. It is never used to open a file.
            item.insert("real", key(item.value("real").toString()));
            item.insert("sha256", item.value("sha256").toString().toLower());
        }
        item.insert("path", path);
        seen.insert(name);
        result.append(item);
    }
    for (const auto& path : forbidden)
        if (!seen.contains(research::folded(path))) result.append(QJsonObject{{"path", path}, {"absent", true}});
    require(result.size() <= limit, "Virtual VR protections exceed VFS path limit");
    return result;
}
}

Layout capture(MOBase::IOrganizer& host, QMainWindow* window, const QString& instance, const QString& boot) {
    Layout layout;
    const auto roots = hostRoots(host, {});
    auto* game = host.managedGame();
    require(game && host.modList() && host.pluginList(), "Game, mod list or plugin list unavailable");
    layout.instance = instance;
    layout.boot = boot;
    layout.profile = host.profileName();
    layout.gameId = game->gameShortName();
    if (layout.gameId == "SkyrimSE") layout.loaderName = skyrim::SE.loader;
    if (layout.gameId == "SkyrimVR") layout.loaderName = skyrim::VR.loader;
    layout.version = game->gameVersion();
    layout.profiles = roots.value("profiles").toString();
    layout.mods = roots.value("mods").toString();
    layout.overwrite = roots.value("overwrite").toString();
    layout.game = roots.value("game").toString();
    layout.hostExe = QDir::toNativeSeparators(QCoreApplication::applicationFilePath());
    layout.plugins = join(QDir::toNativeSeparators(QCoreApplication::applicationDirPath()), "plugins");
    layout.managers = managers(host);
    layout.menu = programs::capture(host, window);
    auto& mods = *host.modList();
    for (const auto& name : mods.allModsByProfilePriority())
        if (mods.state(name).testFlag(MOBase::IModList::STATE_ACTIVE)) layout.enabled.append(name);
    return layout;
}
bool available(MOBase::IOrganizer& host, QMainWindow* window, HostSignals& hooks) {
    if (!window || !window->isEnabled() || QApplication::activeModalWidget() ||
        QApplication::activePopupWidget() || !RefreshClock::idle(host)) return false;
    const auto ping = pingHost(host, window, hooks);
    return ping.value("ok") == true && ping.value("busyKnown") == true && ping.value("busy").isNull();
}

void PassiveSettings::suspend(MOBase::IOrganizer& host, const Layout& layout) {
    if (layout.gameId != "SkyrimSE" || !layout.managers.value(Builder).toBool()) return;
    const auto settings = layout.managers.value("settings").toObject();
    for (const auto* key : {"autobuild", "redirect"}) {
        const auto prior = host.pluginSetting(Builder, key);
        const auto enabled = disk::settingBool(prior);
        require(enabled.isBool() && enabled == settings.value(key), "Root Builder settings changed");
        if (enabled == false) continue;
        changed.insert(key, prior);
        host.setPluginSetting(Builder, key, false);
        require(disk::settingBool(host.pluginSetting(Builder, key)) == false, "Root Builder is not passive");
    }
}
void PassiveSettings::restore(MOBase::IOrganizer& host) {
    if (changed.isEmpty()) return;
    require(host.isPluginEnabled(Builder), "Root Builder unloaded during preparation");
    for (const auto& key : changed.keys()) {
        const auto current = host.pluginSetting(Builder, key);
        const auto previous = changed.value(key);
        if (current != previous) {
            require(disk::settingBool(current) == false, "Root Builder setting ownership lost");
            host.setPluginSetting(Builder, key, previous);
        }
        require(host.pluginSetting(Builder, key) == previous, "Root Builder restoration failed");
        changed.remove(key);
    }
}

Options parse(const Change& change, int capacity) {
    const auto& body = change.args;
    const bool prepare = change.route == "/environment/prepare";
    QSet<QString> keys{"expectedInstance","expectedServerBootId","expectedProfile","operationId",RiskKey,"leaseId"};
    const bool checkpoint = change.route == "/environment/checkpoint";
    if (checkpoint) keys.unite({"launchOperationId", "pairs"});
    if (change.route == "/environment/restore") keys.insert("saveReceipt");
    if (prepare) keys.unite({"sourceProfile","runtime","testProfile","vfsPins","orderSha256","saveFixture",
                             "copiedProfileMods","vrCalibration","stagedPlugins","ownedSaves","screenshots",
                             "activationHandStartupFixture","requiredMods","pluginOrder","protectConfigs","originalSaves"});
    for (const auto& name : body.keys()) require(keys.contains(name), "Unsupported environment option: " + name);
    static const QRegularExpression leaseId(R"(\A[0-9a-f]{32}\z)");
    Options options;
    auto& lease = options.lease;
    lease.id = body.value("leaseId").toString();
    require(leaseId.match(lease.id).hasMatch() && body.value("expectedInstance") == change.instance &&
            body.value("expectedServerBootId") == change.boot && body.value("expectedProfile") == change.profile &&
            !body.value("operationId").toString().trimmed().isEmpty(), "Expected leaseId and bound operation");
    if (checkpoint) {
        options.launch = body.value("launchOperationId").toString();
        options.pairs = body.value("pairs").toArray();
        require(!options.launch.isEmpty() && body.value("pairs").isArray() && options.pairs.size() <= MaxOwnedPairs,
                "Expected launchOperationId and a complete list of up to eight save pairs");
    }
    if (!prepare) return options;
    options.requirements = Requirements::parse(body);
    for (const auto* key : {"protectConfigs", "originalSaves"})
        require(!body.contains(key) || body.value(key) == true, "Omit unrequested original-input protections");
    options.protectConfigs = body.contains("protectConfigs");
    options.originalSaves = body.contains("originalSaves");
    lease.source = body.value("sourceProfile").toString();
    lease.runtime = body.value("runtime").toString();
    options.target = body.value("testProfile").toString();
    static const QRegularExpression owned(R"(\AAutotest-\d{8}-\d{6}-[0-9a-f]{6}\z)");
    require(owned.match(options.target).hasMatch() && research::validPart(lease.source),
            "Expected an existing source and a new Autotest-YYYYMMDD-HHMMSS-xxxxxx profile");
    require(lease.runtime == "se" || lease.runtime == "vr-virtual" || lease.runtime == "vr-hardware",
            "Invalid runtime");
    if (body.contains("orderSha256")) {
        options.order = body.value("orderSha256").toObject();
        require(options.order.size() == 3, "Expected three order hashes");
        for (const auto* file : {"modlist.txt","plugins.txt","loadorder.txt"}) {
            const auto value = options.order.value(file);
            require(validSha(value), "Invalid profile order hash");
            options.order.insert(file, value.toString().toLower());
        }
    }
    if (body.contains("copiedProfileMods")) {
        require(!lease.vr() && !options.order.isEmpty(), "Profile reduction requires SE and a pinned source order");
        options.selection = Selection::parse(body.value("copiedProfileMods"));
    }
    if (body.contains("vrCalibration")) {
        options.calibration = body.value("vrCalibration").toObject();
        require(lease.virtualVr() && options.calibration.size() == 2 &&
                Registry::validId(options.calibration.value("resourceId").toString()) &&
                validSha(options.calibration.value("sourceSha256")),
                "Expected one registered virtual VR calibration and source SHA-256");
    }
    if (body.contains("saveFixture")) {
        const auto pair = body.value("saveFixture").toObject();
        const auto stem = pair.value("saveStem").toString();
        static const QRegularExpression safeStem(R"(\A[A-Za-z0-9_-]{1,250}\z)");
        require(pair.size() == 3 && safeStem.match(stem).hasMatch() && research::validPart(stem) &&
                validSha(pair.value("essSha256")) && validSha(pair.value("skseSha256")),
                "Expected one save stem and both fixture SHA-256 values");
        options.fixture = SaveSpec{stem, pair.value("essSha256").toString().toLower(),
                                  pair.value("skseSha256").toString().toLower()};
    }
    if (body.contains("activationHandStartupFixture")) {
        require(lease.virtualVr() && body.value("activationHandStartupFixture") == true,
                "The activation-hand fixture requires an explicit virtual VR request");
        options.activationHand = true;
    }
    if (body.contains("screenshots")) {
        const auto request = body.value("screenshots").toObject();
        require(request.size() == 1 && request.value("mode") == "native", "Expected native profile screenshots");
        options.screenshots = true;
    }
    if (body.contains("ownedSaves")) {
        const auto saves = body.value("ownedSaves").toObject();
        require(!options.fixture && saves.size() == 2 && saves.value("mode") == "devbench-files" &&
                validSha(saves.value("devbenchSha256")), "Owned saves need NEW mode and a DevBench files pin");
        options.devbench = saves.value("devbenchSha256").toString().toLower();
    }
    options.pins = normalize(body.value("vfsPins"), lease, capacity);
    if (body.contains("stagedPlugins")) {
        options.plugins = body.value("stagedPlugins").toArray();
        require(!options.plugins.isEmpty() && options.plugins.size() <= capacity, "Expected registered plugins within VFS limits");
        QSet<QString> names;
        for (const auto& item : options.plugins) {
            const auto row = item.toObject();
            const auto path = row.value("destination").toString();
            const auto name = research::folded(path);
            require(row.size() == 3 && Registry::validId(row.value("resourceId").toString()) &&
                    validSha(row.value("sha256")) && Resource::pluginDestination(path) && !names.contains(name),
                    "Expected a registered plugin ID, digest and unique SKSE destination");
            names.insert(name);
        }
    }
    return options;
}
// A registered or caller-pinned DevBench may already be present. Otherwise
// resolve the real provider through MO2 and retain that path after prepare.
void pinDevbench(QJsonArray& pins, const QString& digest, int capacity) {
    const QString target = "SKSE/Plugins/devbench.dll";
    for (const auto& item : pins) {
        const auto row = item.toObject();
        if (row.value("path").toString().compare(target, Qt::CaseInsensitive)) continue;
        require(row.value("sha256") == digest, "Conflicting DevBench VFS pin");
        return;
    }
    require(pins.size() < capacity, "No VFS capacity for the DevBench pin");
    pins.append(QJsonObject{{"path", target}, {"sha256", digest}, {"resolveOnPrepare", true}});
}

Adapter organizerAdapter(MOBase::IOrganizer& host, QMainWindow* main, HostSignals& hooks,
                         OrganizerRead& reader, const HostConfig& config) {
    const QPointer<QMainWindow> window(main);
    return {
        hooks.mutations,
        [&host] { return host.profileName(); },
        [&host] {
            const auto* game = host.managedGame();
            require(game, "Game unavailable");
            return game->primaryPlugins();
        },
        [&host](bool includePlugins) {
            auto* list = host.modList();
            require(list, "Could not verify profile activation");
            Activation state;
            QMap<int, QString> mods;
            for (const auto& name : list->allModsByProfilePriority()) {
                if (!list->state(name).testFlag(MOBase::IModList::STATE_ACTIVE)) continue;
                const auto* item = list->getMod(name);
                require(item, "Active mod is unavailable");
                if (item->isForeign() || item->isOverwrite() || item->isSeparator()) continue;
                const auto priority = list->priority(name);
                require(priority >= 0 && !mods.contains(-priority), "Ambiguous active mod priority");
                mods.insert(-priority, name);
            }
            state.mods = mods.values();
            if (!includePlugins) return state;
            auto* plugins = host.pluginList();
            require(plugins, "Could not verify plugin activation");
            state.readPlugins(inventory::pluginOrder(*plugins));
            return state;
        },
        [&host, window, &hooks] { return available(host, window, hooks); },
        [&host, window, instance = config.options.instance, boot = config.options.boot] {
            require(window, "MO2 window unavailable");
            return capture(host, window, instance, boot);
        },
        [&reader] {
            auto result = reader.order();
            result.remove("bridgeMutation");
            return result;
        },
        [&reader, budget = config.verifyBytes, timeout = config.verifyMs](const QJsonObject& body, const Change* writer) {
            return reader.verify(body, budget, timeout, false, writer);
        },
        [&host](PassiveSettings& state, const Layout& layout) { state.suspend(host, layout); },
        [&host](PassiveSettings& state) { state.restore(host); },
        [window](const QString& name, bool add, const Catalog& messages) {
            profiles::registerTemporary(window, name, add, messages);
        },
        [&host, window](const Change& change, const QString& name) { choose(host, window, change, name); },
        [&host](const Layout& layout) {
            const auto root = profilePath(layout, layout.profile);
            const auto active = [&] {
                require(layout.gameId == "SkyrimSE" && layout.profile == host.profileName() &&
                        research::localPath(host.profilePath()) == root, "Selected copy changed before writing order");
            };
            active();
            const auto* features = host.gameFeatures();
            const auto writer = features ? features->gameFeature<MOBase::GamePlugins>() : nullptr;
            require(writer && host.pluginList(), "MO2 cannot persist the selected test profile");
            const research::LocalFolder anchor(root);
            for (const auto* leaf : {"plugins.txt", "loadorder.txt"})
                order::Document(join(root, leaf)).replaceable();
            writer->writePluginLists(host.pluginList());
            active();
            require(order::preservation(host).value("persisted") == true,
                    "Saved plugin order differs from the selected test profile");
        },
        config.verifyBytes,
        [] {
            const auto path = QStandardPaths::writableLocation(QStandardPaths::DocumentsLocation);
            require(!path.isEmpty(), "Windows Documents directory unavailable");
            return research::localPath(path);
        }
    };
}

void capabilities(SessionOptions& options, const QString& game) {
    if (game == "SkyrimSE") options.capabilities.insert("environmentCopiedProfileMods", SelectionSchema);
    if (game == "SkyrimVR") {
        options.capabilities.insert("environmentVrCalibration", CalibrationSchema);
        options.capabilities.insert("environmentActivationHand", "virtual-vr-wands/1");
    }
    options.capabilities.insert("environmentResources", ResourceSchema);
    options.capabilities.insert("environmentStagedPlugins", StagingSchema);
    options.capabilities.insert("environmentDevBenchConfig", "registered-json/1");
    options.capabilities.insert("environment", Schema);
    options.capabilities.insert("environmentScope", "profile-vfs-deployment/1");
    options.capabilities.insert("environmentSaveFixture", SaveFixtureSchema);
    options.capabilities.insert("environmentOwnedSaves", OwnedSchema);
    options.capabilities.insert("environmentScreenshots", ScreenSchema);
    options.capabilities.insert("environmentSourceOrder", "profile-order/1");
    options.capabilities.insert("environmentConfigProtection", "source-mod-configs/1");
    options.capabilities.insert("environmentOriginalSaves", "original-saves/1");
    options.capabilities.insert("environmentProbeCheck", "physical-alias/1");
    options.capabilities.insert("environmentSourceDevBench", "source-devbench/1");
    options.capabilities.insert("environmentRequirements", "profile-requirements/1");
}

void routes(Host& bindings) {
    bindings.queries.insert("/environment", http::Access::Full);
    bindings.changes.insert("/environment/prepare", "environmentPrepare");
    bindings.changes.insert("/environment/restore", "environmentRestore");
    bindings.changes.insert("/environment/checkpoint", "environmentCheckpoint");
}

namespace {
// A donor profile may be inactive. Discover a unique loose provider using
// its pinned mod list, then let /environment/prepare verify the live VFS.
QJsonObject sourceDevBench(const Layout& host, const QString& selected) {
    constexpr auto relative = "SKSE/Plugins/devbench.dll";
    const auto mods = active(host, selected);
    const auto find = [&]() {
        require(disk::ReadLock(join(host.game, QString("Data/") + relative)).missing(),
                "Unmanaged DevBench provider in game Data");
        QJsonObject provider;
        auto consider = [&](const QString& root, QJsonValue mod) {
            const auto path = join(root, relative);
            if (disk::ReadLock(path).missing()) return;
            require(provider.isEmpty(), "Ambiguous source DevBench providers");
            provider = {{"mod", mod}, {"real", path}};
        };
        for (const auto& name : mods) consider(join(host.mods, name), name);
        consider(host.overwrite, QJsonValue::Null);
        require(!provider.isEmpty(), "Missing source DevBench provider");
        return provider;
    };
    auto provider = find();
    const auto path = provider.value("real").toString();
    const disk::ReadLock lock(path);
    require(!lock.missing(), "DevBench provider disappeared");
    const auto proof = pin(path);
    require(proof.value("size").toInteger() > 0 && find() == provider, "Source DevBench provider changed");
    provider.insert("sha256", proof.value("sha256"));
    return provider;
}
}

QJsonObject sourceOrder(const Layout& host, const QString& source, const Catalog& messages, QJsonObject* devbench) {
    const auto selected = disk::selectedProfile(host.profiles, source, messages);
    require(selected == source, "Use the exact source profile name");
    const auto root = profilePath(host, selected);
    // Keep the three files read-locked together. Never return a composite
    // assembled from different generations of the order documents.
    const disk::ReadLock mods(join(root, "modlist.txt")), plugins(join(root, "plugins.txt")),
                         order(join(root, "loadorder.txt"));
    require(!mods.missing() && !plugins.missing() && !order.missing(), "Missing profile order document");
    if (devbench) *devbench = sourceDevBench(host, selected);
    return orderFiles(host, selected);
}

QFuture<QJsonArray> mappings(const Verify& verify, const Layout& host, const QJsonArray& paths, const Change* writer) {
    const QJsonObject request{{"paths", paths}, {"expectedInstance", host.instance},
                              {"expectedServerBootId", host.boot}, {"expectedProfile", host.profile}};
    return verify(request, writer).then([paths, profile = host.profile](const QJsonObject& result) {
        const auto files = result.value("files").toArray();
        require(files.size() == paths.size() && result.value("profile") == profile &&
                result.value("complete") == true, "VFS mapping or hash observation incomplete");
        for (qsizetype i = 0; i < files.size(); ++i) {
            const auto row = files.at(i).toObject();
            require(row.value("path") == paths.at(i), "Unexpected VFS item");
            const auto origins = row.value("origins").toArray();
            if (row.value("status") == "not-found") {
                require(row.value("origins").isArray() && origins.isEmpty() && row.value("winner").isNull() &&
                        row.value("real").isNull() && row.value("archive").isNull() && row.value("sha256").isNull(),
                        "Contradictory VFS absence");
            } else {
                require(row.value("status") == "verified" && row.value("archive").isNull() &&
                        !origins.isEmpty() && origins.first() == row.value("winner") &&
                        !row.value("winner").toString().isEmpty() && validSha(row.value("sha256")),
                        "No verifiable loose VFS winner");
                (void)key(row.value("real").toString());
            }
        }
        return files;
    });
}

QFuture<QJsonObject> vfs(const Verify& verify, const Layout& host, const QJsonArray& pins, const Change* writer) {
    if (pins.isEmpty())
        return QtFuture::makeReadyValueFuture(QJsonObject{{"checked", 0}, {"mismatches", 0}, {"items", QJsonArray{}}});
    QJsonArray paths;
    for (const auto& pin : pins) paths.append(pin.toObject().value("path"));
    return mappings(verify, host, paths, writer).then([pins](const QJsonArray& files) {
        int mismatches = 0;
        QJsonArray items;
        for (qsizetype i = 0; i < files.size(); ++i) {
            const auto expected = pins.at(i).toObject();
            auto row = files.at(i).toObject();
            const auto status = row.value("status");
            const bool matches = expected.value("absent") == true ? status == "not-found" :
                status == "verified" && (expected.value("resolveOnPrepare") == true ||
                key(row.value("real").toString()) == expected.value("real").toString()) &&
                row.value("sha256") == expected.value("sha256");
            mismatches += !matches;
            row.insert("matches", matches);
            row.insert("expected", expected);
            items.append(row);
        }
        return QJsonObject{{"checked", files.size()}, {"mismatches", mismatches}, {"items", items}};
    });
}
}
