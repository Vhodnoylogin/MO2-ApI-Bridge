#include "environment_input.h"
#include "skyrim_executables.h"
#include "text.h"
#include <QDir>
#include <QRegularExpression>
#include <QCryptographicHash>

namespace bridge::environment {
namespace {
using namespace research;

constexpr auto Package = "b1c2ae18837b625016a125d7e8897d6f7b73016bef6d64ddd398c7643b898e9f";
constexpr auto StockOpenVr = "d079238dae5a1cbfbcba014b644ad550a5c8c088007097a463a94b6ad6f7e184";
const QStringList VrBundle{skyrim::VR.loader, "sksevr_1_4_15.dll", "sksevr_steam_loader.dll"};

QString gameCache(QString directory, const QString& game) {
    auto folder = game;
    folder.replace(' ', '_').replace('.', '_').remove(QRegularExpression(R"([<>:|*\\/"?])"));
    return join(directory, folder + "/1_4_15_0");
}

QJsonObject menuEntry(const Layout& host, const QString& loader) {
    const auto catalog = host.menu.read();
    QJsonObject found;
    for (const auto& item : catalog.value("programs").toArray()) {
        const auto row = item.toObject();
        if (row.value("title") != "SKSE") continue;
        const auto binary = row.value("binary").toString();
        const auto cwd = row.value("cwd").toString();
        require(found.isEmpty() && key(binary) == key(loader) &&
                (cwd.isEmpty() || key(cwd) == key(host.game)) &&
                row.value("arguments").toString().trimmed().isEmpty(), "Unexpected SKSE registration");
        found = row;
    }
    require(!found.isEmpty() && (catalog.value("menuMatches").toBool() || found.value("source") == "game"),
            "Registered SKSE launcher unavailable or menu changed");
    return found;
}
void checkPackage(const Layout& host, const Lease& lease, QJsonObject& result) {
    const auto plugin = join(host.plugins, "rootbuilder");
    const auto inventory = scan(plugin, Kind::Plugin);
    require(inventory.fingerprint() == Package, "Root Builder package is not the verified 5.1.1 build");
    const auto settings = host.managers.value("settings").toObject();
    require(settings.value("copyfiles") == "**" && settings.value("linkfiles") == "" &&
            settings.value("usvfsfiles") == "" && settings.value("migrated") == true &&
            settings.value("autobuild").isBool() && settings.value("redirect").isBool(),
            "Unsupported Root Builder copy settings");
    if (lease.vr()) {
        for (const auto* key : {"backup", "cache", "hash", "autobuild"})
            require(settings.value(key) == true, "Automatic Root Builder copy settings required");
        const auto exclusions = settings.value("exclusions").toString().toLower().split(',', Qt::SkipEmptyParts);
        require(QSet<QString>(exclusions.begin(), exclusions.end()) ==
                QSet<QString>{"data", "data files", "morrowind.ini", "saves"}, "Unknown Root Builder exclusions");
    } else {
        require(settings.value("autobuild") == false && settings.value("redirect") == false,
                "Passive SE requires Root Builder autobuild and redirect to be off");
    }
    result.insert("pluginTreeSha256", Package);
    result.insert("settings", settings);
}
void noBuild(const Inventory& data) {
    require(!data.directories.isEmpty(), "Missing Root Builder data");
    for (const auto& name : data.files.keys())
        require(name.section('/', -1).compare("BuildData.json", Qt::CaseInsensitive) != 0,
                "Existing Root Builder deployment is not owned by this lease");
}

QJsonObject cache(const QString& path) {
    require(folder(join(path, "Backup")), "Missing version-specific Root Builder backup");
    const auto entries = document(join(path, "GameData.json"));
    require(!entries.isEmpty() && entries.size() <= 20000, "Invalid Root Builder cache size");
    QJsonObject rows;
    for (auto it = entries.begin(); it != entries.end(); ++it) {
        const auto data = it.value().toObject();
        const auto relative = data.value("Relative").toString().replace('\\', '/');
        const auto canonical = folded(relative);
        const auto root = canonical.section('/', 0, 0);
        require(data.size() == 4 && validMember(relative) &&
                folded(QString(it.key()).replace('\\', '/')) == canonical && !rows.contains(canonical) &&
                root != "data" && root != "saves" && root != "data files" && root != "morrowind.ini" &&
                data.value("Hash").isString() && data.value("Hash").toString().size() <= 128 &&
                data.value("Size").toInteger(-1) >= 0 && data.value("Modified").isDouble(), "Invalid Root Builder cache member");
        rows.insert(canonical, data);
    }
    return rows;
}

struct Winners {
    QJsonObject rows, counts, inputs;
    void add(const QString& name, const QString& directory, const Inventory& files) {
        inputs.insert(name, files.fingerprint());
        for (auto it = files.files.begin(); it != files.files.end(); ++it) {
            const auto relative = folded(it.key());
            const auto root = relative.section('/', 0, 0);
            require(root != "skyrimvr.exe" && root != "skyrimse.exe", "A mod would replace the game executable");
            auto record = it.value().toObject();
            record.insert("source", join(directory, it.key()));
            record.insert("mod", name);
            rows.insert(relative, record);
            counts.insert(relative, counts.value(relative).toInt() + 1);
        }
    }
};

Winners rootFiles(const Layout& host, const Lease& lease) {
    Winners result;
    const auto mods = active(host, host.profile);
    const QSet<QString> enabled(host.enabled.cbegin(), host.enabled.cend());
    const research::LocalFolder base(host.mods);
    for (const auto& name : mods) {
        const auto root = base.child(name).child("Root");
        if (!root.exists()) continue;
        require(lease.vr(), "Passive SE forbids enabled Root folders");
        require(enabled.contains(name), "Root provider is not enabled in the running MO2");
        result.add(name, root.path(), scan(root.path(), Kind::Root));
    }
    const auto root = join(host.overwrite, "Root");
    if (folder(root)) {
        require(lease.vr() || children(root).isEmpty(), "Passive SE requires an empty Overwrite root");
        result.add("Overwrite", root, scan(root, Kind::Root));
    }
    return result;
}

QString sourcePath(const Bindings& links, const QString& target) {
    return links.targets.value(key(target), target);
}

QJsonObject verifyVr(const Layout& host, const Lease& lease, const Winners& plan,
                     const QString& directory, const Bindings& links) {
    const auto rows = cache(directory);
    require(rows.contains("skyrimvr.exe"), "Game not covered by Root Builder cache");
    QString provider;
    QJsonObject bundle;
    for (const auto& name : VrBundle) {
        const auto entry = plan.rows.value(name).toObject();
        const auto mod = entry.value("mod").toString();
        require(plan.counts.value(name) == 1 && !mod.isEmpty() && mod != "Overwrite" &&
                (provider.isEmpty() || provider == mod), "Missing, shadowed or ambiguous SKSEVR bundle: " + name);
        provider = mod;
        bundle.insert(name, entry.value("sha256"));
    }
    for (auto it = plan.rows.begin(); it != plan.rows.end(); ++it) {
        const auto member = it.key();
        const auto target = join(host.game, member);
        require(!links.targets.contains(key(target)), "Root Builder conflicts with RootDNA");
        for (const auto& link : links.targets.keys())
            require(!below(target, link) && !below(link, target), "Overlapping Root Builder and RootDNA ownership");
        const auto cached = rows.value(member).toObject();
        // Never allow an unmanaged existing file to disappear on Clear.
        if (const auto existing = optional(target, 256 << 20)) {
            const auto hash = sha256(*existing);
            const auto backup = optional(join(directory, "Backup/" + member), 256 << 20);
            require(!cached.isEmpty() && backup && sha256(*backup) == hash && linkCount(target) == 1,
                    "Existing root file has no matching stock backup: " + member);
        } else require(cached.isEmpty(), "Cached root file missing: " + member);
    }
    if (lease.virtualVr()) {
        require(!plan.rows.contains("openvr_api.dll"), "Virtual VR cannot replace stock OpenVR");
        const auto backup = pin(join(directory, "Backup/openvr_api.dll"));
        const auto current = pin(sourcePath(links, join(host.game, "openvr_api.dll")));
        require(backup == current && backup.value("sha256") == StockOpenVr, "OpenVR does not match its verified backup");
    }
    return {{"mode", "copy-5.1.1"}, {"loaderMod", provider}, {"bundleSha256", bundle},
        {"winners", plan.rows.size()}, {"winnersSha256", digest(plan.rows)}, {"inputsSha256", digest(plan.inputs)}};
}
}

Proof inspect(const Layout& host, const Lease& lease) {
    require(host.gameId == (lease.vr() ? "SkyrimVR" : "SkyrimSE"), "Runtime and game do not match");
    const auto game = join(host.game, lease.vr() ? skyrim::VR.game : skyrim::SE.game);
    const auto& loaderName = host.loaderName;
    require(!loaderName.isEmpty(), "No loader for this game");
    Proof proof;
    proof.loader = join(host.game, loaderName);
    const auto source = orderFiles(host, lease.source), current = orderFiles(host, host.profile);
    for (const auto& path : {host.mods, host.profiles, host.overwrite, host.plugins}) {
        require(folder(path) && key(host.game) != key(path) && !below(host.game, path) && !below(path, host.game),
                "Missing or overlapping game and MO2 roots");
    }
    auto& evidence = proof.evidence;
    evidence.insert("sourceOrder", source);
    evidence.insert("profileOrder", current);
    evidence.insert("manager", pin(host.hostExe));
    evidence.insert("game", pin(game));
    evidence.insert("gameVersion", host.version);
    evidence.insert("launcher", menuEntry(host, proof.loader));
    const auto links = integrations(host, lease);
    evidence.insert("rootDNA", links.dna);
    evidence.insert("fileWatchdog", links.watchdog);
    const auto data = join(host.plugins, "data/RootBuilder");
    QJsonObject builder;
    const bool enabled = host.managers.value(Builder).toBool();
    if (enabled) {
        checkPackage(host, lease, builder);
        const auto inventory = scan(data, Kind::Plain);
        noBuild(inventory);
        if (lease.vr()) {
            const auto winners = rootFiles(host, lease);
            if (!winners.rows.isEmpty()) {
                proof.winners = winners.rows;
                proof.cache = gameCache(data, host.game);
                const auto plan = verifyVr(host, lease, winners, proof.cache, links);
                for (auto it = plan.begin(); it != plan.end(); ++it) builder.insert(it.key(), it.value());
                evidence.insert("loader", winners.rows.value(loaderName));
            }
        } else {
            rootFiles(host, lease);
            builder.insert("mode", "se-passive-5.1.1");
            proof.passive = true;
        }
        builder.insert("data", inventory.evidence());
    } else if (folder(data)) {
        noBuild(scan(data, Kind::Plain));
    }
    if (!evidence.contains("loader")) {
        const auto path = sourcePath(links, proof.loader);
        auto info = pin(path);
        info.insert("source", path);
        evidence.insert("loader", info);
        if (builder.isEmpty()) builder.insert("mode", links.targets.isEmpty() ? "deployed" : "rootdna-deployed");
        else if (!builder.contains("mode")) builder.insert("mode", "deployed");
    }
    evidence.insert("rootBuilder", builder);
    if (lease.vr()) {
        const auto vr = pin(sourcePath(links, join(host.game, "openvr_api.dll")));
        if (lease.virtualVr())
            require(vr.value("sha256") == StockOpenVr, "Virtual VR requires stock openvr_api.dll");
        evidence.insert("openVR", vr);
    }
    const auto names = links.targets.keys();
    proof.original = scan(host.game, Kind::Game, QSet<QString>(names.begin(), names.end()));
    evidence.insert("gameRoot", proof.original.evidence());
    require(source == orderFiles(host, lease.source) && current == orderFiles(host, host.profile),
            "Profile order changed during deployment verification");
    return proof;
}

void checkProviders(const Layout& host, const Lease& lease, const Proof& proof) {
    const auto plan = rootFiles(host, lease);
    const auto builder = proof.evidence.value("rootBuilder").toObject();
    require(!plan.rows.isEmpty() && plan.rows == proof.winners &&
            builder.value("inputsSha256") == digest(plan.inputs), "Root Builder sources changed");
    require(scan(join(host.plugins, "rootbuilder"), Kind::Plugin).fingerprint() == Package,
            "Root Builder plugin changed");
}

QSet<QString> returnBindings(const Layout& prepared, const Lease& lease, const Proof& proof) {
    const auto& expected = proof.evidence;
    const auto bindings = integrations(prepared, lease, true);
    require(expected.value("rootDNA") == bindings.dna, "RootDNA ownership or deployment changed");
    const auto prior = expected.value("fileWatchdog").toObject();
    require(prior.value("staging") == bindings.watchdog.value("staging") &&
            prior.value("implementation") == bindings.watchdog.value("implementation"),
            "File Watchdog source binding or implementation changed");
    const auto routes = bindings.watchdog.value("profiles").toArray();
    for (const auto& item : prior.value("profiles").toArray())
        require(routes.contains(item), "File Watchdog route changed");
    const auto paths = bindings.targets.keys();
    return {paths.begin(), paths.end()};
}

void checkReturned(const Layout& prepared, const Lease& lease, const Proof& proof) {
    const auto& expected = proof.evidence;
    const auto tree = scan(prepared.game, Kind::Game, returnBindings(prepared, lease, proof));
    require(expected.value("gameRoot") == tree.evidence(), "Game root was not restored to its original contents");
    const auto base = join(prepared.plugins, "data/RootBuilder");
    if (prepared.managers.value(Builder) == true) {
        const auto data = scan(base, Kind::Plain);
        noBuild(data);
        require(scan(join(prepared.plugins, "rootbuilder"), Kind::Plugin).fingerprint() == Package &&
                expected.value("rootBuilder").toObject().value("data") == data.evidence(),
                "Root Builder files, backups or cache changed");
    } else if (folder(base)) noBuild(scan(base, Kind::Plain));
}
}
