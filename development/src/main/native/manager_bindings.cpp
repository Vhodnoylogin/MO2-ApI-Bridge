#include "environment_input.h"
#include "text.h"
#include "host_files.h"
#include <QSettings>
#include <QDir>

namespace bridge::environment {
namespace {
using namespace research;

QString member(const QJsonObject& value, const char* name) {
    const auto field = value.value(name).toString();
    require(!field.isEmpty(), "Missing manager field " + QString::fromLatin1(name));
    return field;
}
QJsonArray list(const QJsonObject& value, const char* name) {
    require(value.value(name).isArray(), "Invalid manager list " + QString::fromLatin1(name));
    return value.value(name).toArray();
}

void verifyCode(const Layout& host, const QString& directory, const QMap<QString, QString>& pins) {
    for (auto it = pins.begin(); it != pins.end(); ++it)
        require(sha256(readFile(join(host.plugins, directory + '/' + it.key()))) == it.value(),
                "Unverified manager implementation: " + directory);
}

void checkGame(const Layout& host, const QJsonObject& object, const QString& profile) {
    require(object.value("profile") == profile && object.value("schema_version") == 1 &&
            key(member(object, "game_root")) == key(host.game), "RootDNA game or profile mismatch");
    if (object.contains("game_identity"))
        require(key(member(object.value("game_identity").toObject(), "root")) == key(host.game),
                "RootDNA game identity changed");
}

void foreignOwners(const Layout& host, const QString& owner) {
    const auto profiles = join(host.plugins, "data/root_dna/profiles");
    if (!folder(profiles)) return;
    for (const auto& entry : children(profiles)) {
        require(!entry.redirected, "Redirected RootDNA profile");
        if (!entry.directory) continue;
        const auto here = childPath(profiles, entry.name);
        require(!optional(join(here, "rootdna.lock")), "RootDNA operation still active");
        if (key(here) == key(owner)) continue;
        for (const auto* file : {"rootdna_manifest.json", "fw_manifest.json"}) {
            if (const auto raw = optional(join(here, file))) {
                const auto doc = parseObject(*raw);
                require(list(doc, "links").isEmpty() || key(member(doc, "game_root")) != key(host.game),
                        "Another RootDNA profile owns the game root");
            }
        }
    }
}

QJsonObject physical(const QString& path, bool directory) {
    if (!directory) return pin(path);
    require(folder(path), "Missing RootDNA directory");
    return scan(path, Kind::Plain).evidence();
}

struct OwnedLink {
    QString id, kind, target, source;
    QString signature() const {
        return sha256(("rootdna-v1|" + id + '|' + kind + '|' + key(source) + '|' + key(target)).toUtf8());
    }
};
QMap<QString, OwnedLink> planned(const Layout& host, const Lease& lease, const QJsonObject& definition) {
    QMap<QString, OwnedLink> plans;
    const auto donor = active(host, lease.source);
    const auto current = active(host, host.profile);
    for (const auto& value : list(definition, "payloads")) {
        const auto payload = value.toObject();
        const auto mod = member(payload, "mod");
        require(validPart(mod), "Invalid RootDNA provider");
        for (const auto* option : {"follow_mod_state", "return_to_game_on_remove"})
            require(!payload.contains(option) || payload.value(option).isBool(), "Ambiguous RootDNA ownership");
        const auto follows = payload.value("follow_mod_state").toBool(!payload.value("return_to_game_on_remove").toBool());
        if (follows) {
            const auto enabled = donor.contains(mod, Qt::CaseInsensitive);
            require(current.contains(mod, Qt::CaseInsensitive) == enabled, "RootDNA provider status differs in copied profile");
            if (!enabled) continue;
        }
        const auto parent = join(host.mods, mod);
        const auto source = member(payload, "source");
        const auto base = source == "." ? parent : join(parent, source);
        for (const auto& spec : list(payload, "links")) {
            const auto row = spec.toObject();
            OwnedLink link{member(payload, "id"), member(row, "kind"), join(host.game, member(row, "game")),
                           join(base, member(row, "source"))};
            require(link.kind == "file" || link.kind == "directory", "Unsupported RootDNA target");
            const auto dest = key(link.target);
            const auto gameMember = dest.mid(host.game.size() + 1).section('\\', 0, 0);
            require(gameMember != "data" && gameMember != "saves" && gameMember != "data files" &&
                    gameMember != "skyrimse.exe" && gameMember != "skyrimvr.exe", "Unexpected RootDNA target");
            require(!plans.contains(dest) && plans.size() < 4096, "Duplicate or oversized RootDNA plan");
            plans.insert(dest, link);
        }
    }
    return plans;
}

void dna(const Layout& host, const Lease& lease, Bindings& bindings) {
    const auto base = dataPath(host, "root_dna", lease.source);
    foreignOwners(host, base);
    auto raw = optional(join(base, "rootdna_manifest.json"));
    const auto legacy = optional(join(base, "fw_manifest.json"));
    require(!raw || !legacy, "Ambiguous RootDNA manifests");
    if (!raw) raw = legacy;
    const auto config = optional(join(base, "rootdna_definition.json"));
    const bool loaded = host.managers.value(Dna).toBool();
    if (loaded) {
        verifyCode(host, "root_dna", {
            {"__init__.py", "f9391eae66457507d3fadea9697e28164129e463142d6be60e3a5f221cc3c71f"},
            {"root_dna.py", "ad2aa5751b85b4060c1896d586457a03b9b2a83579067d5349c6d60858a3cdb9"},
            {"scanner.py", "78a36ba4e9f8e399e5b343851ab6a6327c2656d02eccb2582b33baee2a17b5dc"}});
        const auto module = document(join(host.plugins, "root_dna/root_dna.module.json"));
        require(module.value("module") == Dna && module.value("api") == 1 && module.value("entry") == "root_dna.py",
                "RootDNA module identity mismatch");
    }
    bindings.dna = {{"enabled", loaded}, {"activeLinks", 0}, {"sourceProfile", lease.source}};
    if (!config && !raw) return;
    require(config.has_value(), "RootDNA manifest has no definition");
    const auto definition = parseObject(*config);
    checkGame(host, definition, lease.source);
    auto plans = planned(host, lease, definition);
    bindings.dna.insert("definitionSha256", sha256(*config));
    if (!raw) {
        require(plans.isEmpty(), "RootDNA deployment missing");
        return;
    }
    const auto manifest = parseObject(*raw);
    checkGame(host, manifest, lease.source);
    QJsonObject proofs;
    for (const auto& value : list(manifest, "links")) {
        const auto record = value.toObject();
        const auto target = key(member(record, "target"));
        require(plans.contains(target), "Undeclared RootDNA link");
        const auto plan = plans.take(target);
        const bool directory = plan.kind == "directory";
        const auto mode = member(record, "link_mode");
        const auto signature = plan.signature();
        require(record.value("id") == plan.id && record.value("kind") == plan.kind &&
                key(member(record, "source")) == key(plan.source) && record.value("signature") == signature &&
                (directory ? mode == "junction" : (mode == "hardlink" || mode == "symlink")),
                "RootDNA record differs from definition");
        const auto marker = join(base, "markers/" + signature + ".json");
        require(key(member(record, "marker")) == key(marker), "RootDNA marker outside profile");
        const auto stamp = document(marker);
        require(stamp.value("signature") == signature && stamp.value("target") == record.value("target") &&
                stamp.value("source") == record.value("source"), "RootDNA ownership mismatch");
        requireLink(plan.target, plan.source, mode);
        QJsonObject proof{{"mode", mode}, {"marker", digest(stamp)}, {"source", physical(plan.source, directory)}};
        if (!record.value("backup").toString().isEmpty()) {
            const auto backup = member(record, "backup");
            require(below(backup, join(base, "backups")), "RootDNA backup outside profile");
            proof.insert("backup", physical(QDir::toNativeSeparators(backup), directory));
        }
        bindings.targets.insert(target, plan.source);
        proofs.insert(signature, proof);
    }
    require(plans.isEmpty(), "Some RootDNA links are not deployed");
    bindings.dna.insert("manifestSha256", sha256(*raw));
    bindings.dna.insert("deploymentSha256", digest(proofs));
    bindings.dna.insert("activeLinks", proofs.size());
}

QString output(const Layout& host, const QString& profile, const QString& title) {
    const auto path = join(profilePath(host, profile), "settings.ini");
    const disk::ReadSettings held(path);
    if (held.missing()) return {};
    QSettings ini(path, QSettings::IniFormat);
    ini.setFallbacksEnabled(false);
    const auto target = ini.value("custom_overwrites/" + title).toString();
    require(ini.status() == QSettings::NoError, "Cannot verify MO2 output assignment");
    return target;
}
void watchdog(const Layout& host, const Lease& lease, Bindings& bindings, bool returning) {
    const bool loaded = host.managers.value(Watchdog).toBool();
    if (loaded)
        verifyCode(host, "file_watchdog", {{"__init__.py", "5a9aa112f28123118fba389ee0aef7751d10824875fd22fe03f217bec811bf48"}});
    const auto staging = output(host, lease.source, "SKSE");
    const auto runtime = staging.startsWith("FileWatchdog - Runtime Staging Output", Qt::CaseInsensitive);
    require(!runtime || (loaded && validPart(staging) && folder(join(host.mods, staging))),
            "Missing File Watchdog runtime staging");
    bindings.watchdog = {{"enabled", loaded}, {"staging", runtime ? staging : QString{}},
                         {"cleanup", loaded ? "verify-isolated-overwrite" : "none"}};
    if (loaded && host.profile != lease.source) {
        require(output(host, host.profile, "SKSE").isEmpty() &&
                output(host, host.profile, "Start the Mayhem!").isEmpty(),
                "An inherited output binding would bypass the test profile");
        // 4.3.1 also drains unrelated Overwrite files and can prune existing
        // empty output mods on its onFinishedRun hook. Never lend those to it.
        require(children(host.overwrite).isEmpty(), "File Watchdog would process pre-existing Overwrite contents");
        for (const auto* stem : {"Runtime Staging Output","Project Legacy Output","FAM Faces Output",
                                 "Community Shaders Output","Faster File Copy Cache","Cell Offsets Cache",
                                 "Other Overwrite Output"}) {
            const auto shared = join(host.mods, "FileWatchdog - " + QString::fromLatin1(stem));
            require(!folder(shared) && (returning || !folder(shared + " - " + host.profile)),
                    "File Watchdog could modify an existing output mod");
        }
        require(returning || !folder(dataPath(host, "file_watchdog", host.profile)),
                "Unclaimed Watchdog data for the test profile");
        bindings.watchdog.insert("routing", "isolated-overwrite");
        bindings.watchdog.insert("inheritedStaging", false);
        bindings.watchdog.insert("outputProfile", host.profile);
    }
    QJsonArray profiles;
    for (const auto& profile : sorted({lease.source, host.profile})) {
        const auto directory = dataPath(host, "file_watchdog", profile);
        require(!optional(join(directory, "fw_operation.lock")), "File Watchdog operation still active");
        const auto raw = optional(join(directory, "managed_routes.json"));
        if (!raw) continue;
        const auto manifest = parseObject(*raw);
        const auto identity = manifest.value("game_identity").toObject();
        require(manifest.value("version") == 7 && key(member(identity, "root")) == key(host.game),
                "File Watchdog game or version mismatch");
        const auto routes = list(manifest, "routes");
        require(routes.size() <= 4096, "Oversized File Watchdog manifest");
        QSet<QString> links;
        for (const auto& item : routes) {
            const auto row = item.toObject();
            const auto name = member(row, "profile");
            const auto link = key(member(row, "link")), target = key(member(row, "target"));
            require(row.value("ownership") == "fw-owned" && !links.contains(link) &&
                    below(link, host.overwrite) && below(target, host.mods), "Invalid File Watchdog route");
            const auto suffix = link.mid(host.overwrite.size() + 1);
            const auto mod = target.mid(host.mods.size() + 1).section('\\', 0, 0);
            require(mod.startsWith("filewatchdog - ") && suffix.section('\\', 0, 0) != "root" &&
                    key(join(join(host.mods, mod), suffix)) == target, "File Watchdog output path mismatch");
            // 4.3.1 moves files and binds executables. Old junction-based
            // routes are for manual recovery and must not be traversed.
            const LocalFolder parent(link.section('\\', 0, -2));
            if (parent.exists()) {
                for (const auto& entry : parent.entries())
                    if (!entry.name.compare(link.section('\\', -1), Qt::CaseInsensitive))
                        require(!entry.redirected, "File Watchdog legacy link requires recovery");
            }
            require(folder(join(host.mods, mod)), "File Watchdog output mod missing");
            if (name == "skse_runtime") {
                require(runtime && mod == staging.toLower() && suffix == "skse" &&
                        row.value("executables").toArray().contains("SKSE"), "Runtime staging differs from manifest");
                for (const auto& executable : list(row, "executables")) {
                    const auto title = executable.toString();
                    require((title == "Start the Mayhem!" || title == "SKSE") &&
                            output(host, profile, title).toLower() == mod, "File Watchdog binding changed");
                }
            } else require(list(row, "executables").isEmpty(), "Unexpected executable binding");
            links.insert(link);
            bindings.outputs.insert(target);
        }
        profiles.append(QJsonObject{{"profile", profile}, {"routes", routes.size()},
            {"sha256", digest(QJsonObject{{"routes", routes}, {"game_identity", identity}})}});
    }
    bindings.watchdog.insert("profiles", profiles);
    bindings.watchdog.insert("outputs", bindings.outputs.size());
}
}

Bindings integrations(const Layout& host, const Lease& lease, bool returning) {
    Bindings result;
    dna(host, lease, result);
    watchdog(host, lease, result, returning);
    for (const auto& source : std::as_const(result.targets)) {
        for (const auto& output : std::as_const(result.outputs))
            require(!below(source, output) && !below(output, source) && key(source) != output,
                    "File Watchdog output overlaps a RootDNA source");
    }
    return result;
}
}
