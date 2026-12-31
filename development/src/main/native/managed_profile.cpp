#include "managed_profile.h"
#include "profile_actions.h"
#include "guarded_file.h"
#include <vector>
#include "host_files.h"
#include "text.h"
#include <QDir>
#include <QFile>
#include <QSettings>
#include <QUrl>
#include <QMainWindow>
#include <imoinfo.h>

namespace bridge::environment {
namespace {
using namespace research;
using Overrides = QMap<QString, QString>;

QByteArray settings(QByteArray raw, const Overrides& overrides, const QByteArray& section = "General") {
    // Preserve unmodified settings verbatim, in particular MO2's @ByteArray
    // values and the case and escaping of game-specific INI keys.
    const bool bom = raw.startsWith("\xef\xbb\xbf");
    if (bom) raw.remove(0, 3);
    const QByteArray newline = raw.contains("\r\n") ? "\r\n" : "\n";
    const auto lines = raw.replace("\r\n", "\n").replace('\r', '\n').split('\n');
    auto pending = overrides;
    QByteArray out = bom ? QByteArray("\xef\xbb\xbf") : QByteArray{};
    bool selected = false, found = false;
    auto append = [&](const QString& name) {
        out += name.toUtf8() + '=' + pending.take(name).toUtf8() + newline;
    };
    for (qsizetype index = 0; index < lines.size(); ++index) {
        auto line = lines.at(index).trimmed();
        const auto bare = line.left(line.indexOf(';') >= 0 ? line.indexOf(';') : line.size()).trimmed();
        if (bare.startsWith('[') && bare.endsWith(']')) {
            if (selected) for (const auto& key : pending.keys()) append(key);
            selected = bare.mid(1, bare.size() - 2).trimmed().compare(section, Qt::CaseInsensitive) == 0;
            require(!selected || !found, "Duplicate target section in a profile INI");
            found |= selected;
        } else if ((selected || section == "Main") && bare.contains('=')) {
            const auto key = bare.left(bare.indexOf('=')).trimmed().toLower();
            bool edited = false;
            for (auto it = overrides.begin(); it != overrides.end(); ++it) {
                if (key != it.key().toLatin1().toLower()) continue;
                if (selected) {
                    require(pending.contains(it.key()), "Duplicate profile setting");
                    append(it.key());
                } else out += it.key().toUtf8() + '=' + it.value().toUtf8() + newline;
                edited = true;
                break;
            }
            if (edited) continue;
        }
        if (index + 1 != lines.size() || !lines.last().isEmpty()) out += lines.at(index) + newline;
    }
    if (!found) out += "[" + section + "]" + newline;
    for (const auto& key : pending.keys()) append(key);
    return out;
}

QByteArray detachWatchdog(QByteArray raw) {
    // File Watchdog chooses its staging directory by the *current* profile.
    // An inherited SKSE binding would instead send new files to the donor.
    auto lines = raw.split('\n');
    bool outputs = false;
    for (auto& line : lines) {
        const auto entry = line.trimmed();
        if (entry.startsWith('[')) outputs = entry.toLower() == "[custom_overwrites]";
        const auto separator = entry.indexOf('=');
        if (!outputs || separator <= 0) continue;
        const auto title = QUrl::fromPercentEncoding(entry.left(separator).trimmed());
        if (title != "SKSE" && title != "Start the Mayhem!") continue;
        auto name = entry.mid(separator + 1).trimmed();
        if (name.startsWith('"')) name.remove(0, 1);
        if (name.toLower().startsWith("filewatchdog - runtime staging output"))
            line = line.endsWith('\r') ? "\r" : "";
    }
    return lines.join('\n');
}

QByteArray projectMods(const QByteArray& input, bool virtualVr) {
    if (!virtualVr) return input;
    auto bytes = input;
    const bool bom = bytes.startsWith("\xef\xbb\xbf");
    if (bom) bytes.remove(0, 3);
    auto lines = bytes.split('\n');
    for (auto& line : lines) {
        if (!line.startsWith('+')) continue;
        const auto name = line.mid(1).trimmed().toLower();
        for (const auto* first : {"opencomposite", "open composite"})
            for (const auto* last : {"", " - no grip ready weapon"})
                if (name == QByteArray(first) + " unleashed for skyrim vr" + last) line[0] = '-';
    }
    return (bom ? QByteArray("\xef\xbb\xbf") : QByteArray{}) + lines.join('\n');
}

QStringList orderRows(QByteArray data) {
    if (data.startsWith("\xef\xbb\xbf")) data.remove(0, 3);
    QStringList result;
    for (const auto& line : data.replace('\r', '\n').split('\n')) {
        const auto text = line.trimmed();
        if (!text.isEmpty() && !text.startsWith('#')) result.append(QString::fromLatin1(text.toHex()));
    }
    return result;
}
void writeNew(const QString& path, const QByteArray& bytes) {
    QFile file(path);
    require(file.open(QIODevice::WriteOnly | QIODevice::NewOnly), "Test profile entry already exists");
    require(file.write(bytes) == bytes.size() && file.flush(), "Incomplete profile write");
    file.close();
    require(readFile(path) == bytes, "Profile write did not persist");
}
constexpr auto MoSaveAlias = "__MO_Saves\\";
void checkSaveBackup(const QString& path, const QString& saves) {
    const auto data = optional(join(path, "savepath.ini"), 4096);
    if (!data) return;
    // MO2 backs up the explicit path before substituting __MO_Saves\.
    // Never enable or remove a backup pointing outside this test profile.
    auto lines = *data;
    if (lines.startsWith("\xef\xbb\xbf")) lines.remove(0, 3);
    QSet<QByteArray> fields;
    for (auto row : lines.split('\n')) {
        row = row.trimmed();
        if (row.isEmpty()) continue;
        if (fields.isEmpty()) require(row.toLower() == "[general]", "Unexpected local save section");
        else {
            const auto sep = row.indexOf('=');
            const auto name = row.left(sep).trimmed().toLower();
            const auto value = row.mid(sep + 1).trimmed();
            require(sep > 0 && !fields.contains(name) &&
                    ((name == "slocalsavepath" && value == saves.toUtf8()) ||
                     (name == "busemygamesdirectory" && value == "1")), "Unknown MO2 savepath backup");
            fields.insert(name);
            continue;
        }
        fields.insert("[general]");
    }
    require(fields.contains("slocalsavepath"), "Missing owned path in MO2 backup");
}
void verifyId(const QString& path, const std::optional<DirectoryId>& identity) {
    require(identity && LocalFolder(path).id() == *identity, "Managed profile directory changed");
}
QJsonObject directoryPin(const std::optional<DirectoryId>& id) {
    if (!id) return {};
    return {{"volume", qint64(id->volume)}, {"file", QString::number(id->file)}};
}
}
void TestProfile::create(const Layout& host, const Lease& lease, const QJsonObject& hashes,
                         const std::optional<Selection>& selection, const QStringList& primary) {
    using namespace research;
    original = host.profile;
    sourceName = lease.source;
    require(name.startsWith("Autotest-") && name.size() > 9 && name.size() <= 128 && validPart(name),
            "Expected a fresh Autotest- profile");
    const auto source = profilePath(host, sourceName);
    const auto profiles = LocalFolder(host.profiles);
    for (const auto& entry : profiles.entries())
        require(folded(entry.name) != folded(name), "Test profile already exists");
    path = join(host.profiles, name);
    donor = orderFiles(host, sourceName);
    previous = orderFiles(host, original);
    require(hashes.isEmpty() || donor == hashes, "Stale source profile order");
    (void)active(host, sourceName);
    QMap<QString, QByteArray> inputs;
    qsizetype bytes = 0;
    for (const auto& entry : children(source)) {
        if (entry.directory) continue; // no saves or other nested content
        const auto leaf = entry.name.toLower();
        // Only MO2 and game settings. Do not carry backups, recovery files
        // or executable content across profile boundaries.
        if (leaf == "savepath.ini" || (!leaf.endsWith(".ini") && !leaf.endsWith(".txt"))) continue;
        require(!entry.redirected && !inputs.contains(leaf), "Redirected or duplicate profile input");
        const auto file = join(source, entry.name);
        const auto data = readFile(file);
        bytes += data.size();
        require(inputs.size() < 128 && bytes <= 32 * 1024 * 1024, "Oversized profile");
        if (donor.contains(leaf)) require(donor.value(leaf) == sha256(data), "Source order changed");
        inputs.insert(leaf, data);
    }
    for (const auto& leaf : donor.keys()) require(inputs.contains(leaf), "Missing order input");
    // MO2's Profile constructor touches this file. Only initialize it
    // in the new, owned directory. Preserve any list copied from the donor.
    if (!inputs.contains("archives.txt")) inputs.insert("archives.txt",{});
    inputs["settings.ini"] = settings(inputs.value("settings.ini"), {{"LocalSaves","true"}, {"LocalSettings","true"}});
    if (host.managers.value(Watchdog) == true) inputs["settings.ini"] = detachWatchdog(inputs.value("settings.ini"));
    const Overrides autoSaves{{"bSaveOnPause", "0"}, {"bSaveOnTravel", "0"}, {"bSaveOnWait", "0"}, {"bSaveOnRest", "0"}};
    if (calibration) {
        require(lease.virtualVr(), "Calibration requires a virtual VR profile");
        calibration->remember(inputs);
    }
    if (screenshots) screenshots->checkSettings(inputs, false);
    auto& preferences = inputs["skyrimprefs.ini"];
    preferences = settings(preferences, autoSaves, "Main");
    if (screenshots) preferences = settings(preferences, screenshots->settings(), "Display");
    if (calibration) {
        preferences = settings(preferences, calibration->settings(), "VR");
        calibration->record(preferences);
    }
    localSavePath = join(path, "saves") + "\\";
    for (const auto& leaf : {QString("skyrim.ini"), QString("skyrimcustom.ini"), QString("skyrimvr.ini")}) {
        if (leaf == "skyrimvr.ini" && !inputs.contains(leaf)) continue;
        if (lease.vr() && leaf == "skyrimcustom.ini" && !inputs.contains(leaf)) continue;
        auto raw = inputs.value(leaf);
        Overrides values;
        if (!lease.vr()) values.insert("bAlwaysActive", "1");
        if (raw.toLower().contains("slocalsavepath")) {
            values.insert("sLocalSavePath", MoSaveAlias);
            values.insert("bUseMyGamesDirectory", "1");
        }
        inputs[leaf] = values.isEmpty() ? raw : settings(raw, values);
    }
    if (screenshots) screenshots->checkSettings(inputs, true);
    if (selection) {
        require(!lease.vr() && hashes == donor, "A reduced SE profile requires all three source order hashes");
        reduction = Reduction::apply(inputs, *selection, donor, primary);
    } else inputs["modlist.txt"] = projectMods(inputs.value("modlist.txt"), lease.virtualVr());
    for (const auto& leaf : donor.keys()) projected.insert(leaf, QJsonArray::fromStringList(orderRows(inputs[leaf])));
    require(QDir(host.profiles).mkdir(name), "Cannot reserve a new test profile");
    const LocalFolder target(path);
    identity = target.id();
    require(QDir(path).mkdir("saves"), "Cannot reserve private saves");
    saves = target.child("saves").id();
    for (auto it = inputs.begin(); it != inputs.end(); ++it) {
        writeNew(join(path, it.key()), it.value());
        files.insert(it.key());
    }
    originalMods = active(host, name);
    checkOriginal(host);
}

void TestProfile::prepareSaves(const Layout& host, const Lease& lease, const QString& devbenchSha256) {
    require(saves && !fixture && !ownedSaves, "New saves require an isolated profile without a fixture");
    ownedSaves = OwnedSaves::create(host, lease, name, join(path, "saves"), *saves, devbenchSha256);
}

void TestProfile::stageFixture(const Layout& host, const SaveSpec& spec) {
    require(!fixture && identity && saves && path == join(host.profiles, name) && name != sourceName,
            "Expected a newly created profile for the save pair");
    verifyId(path, identity);
    fixture = SaveFixture::stage(spec, join(profilePath(host, sourceName), "saves"), join(path, "saves"), *saves);
}

void TestProfile::verifyTweaks() const {
    if (files.contains("initweaks.ini")) return;
    const auto root = research::LocalFolder(path);
    if (!generatedTweaks) {
        require(!optional(join(path, "initweaks.ini")), "Unclaimed MO2 tweaks file");
        return;
    }
    require(root.stamp("initweaks.ini") == *generatedTweaks, "Generated MO2 tweaks file changed");
}

void TestProfile::noteDispatch() noexcept {
    if (screenshots) screenshots->noteDispatch();
    // MO2 writes this file synchronously during startApplication. Claim only
    // the observed file inside our pinned directory, never a later replacement.
    if (files.contains("initweaks.ini")) return;
    try {
        verifyId(path, identity);
        auto stamp = research::LocalFolder(path).stamp("initweaks.ini");
        if (stamp.regular && linkCount(join(path, "initweaks.ini")) == 1) generatedTweaks = stamp;
    } catch (...) {
        // Do not discard the process handle or suppress launch reporting.
        // An unclaimed file blocks subsequent verification and cleanup.
    }
}

void TestProfile::checkOriginal(const Layout& host) const {
    require(donor == orderFiles(host, sourceName) && previous == orderFiles(host, original),
            "Source or original profile order changed");
}
void TestProfile::verify(const Layout& host, const Lease& lease, bool beforeRun) const {
    require(host.profile == name && sourceName == lease.source && path == join(host.profiles, name),
            "Unexpected managed profile");
    checkOriginal(host);
    verifyId(path, identity);
    verifyId(join(path, "saves"), saves);
    verifyTweaks();
    // An unexpected new save must stop a launch or profile removal. It must
    // not prevent returning an already deployed Root Builder copy after exit.
    if (beforeRun) {
        if (screenshots) screenshots->checkProfile(path);
        if (calibration) calibration->checkPreferences(readFile(join(path, "skyrimprefs.ini")));
        if (fixture) fixture->check();
        else if (ownedSaves) ownedSaves->check();
        else require(research::children(join(path, "saves")).isEmpty(), "Unexpected saves in new profile");
    }
    checkSaveBackup(path, localSavePath);
    const auto flags = disk::profileFlags(host.profiles, name);
    require(flags.value("localSaves") == true && flags.value("localSettings") == true, "Profile is not isolated");
    require(originalMods == active(host, name), "Enabled profile mods changed");
    for (const auto& title : originalMods)
        require(host.enabled.contains(title), "Enabled source mod unavailable in MO2: " + title);
    for (const auto& leaf : projected.keys()) {
        const auto expected = projected.value(leaf).toVariant().toStringList();
        const auto raw = readFile(join(path, leaf));
        const auto actual = orderRows(raw);
        if (actual == expected) continue;
        if (reduction && leaf != "modlist.txt") {
            reduction->checkRewrite(leaf, raw);
            continue;
        }
        // MO2 may prepend or interleave disabled registrations at activation.
        // Each extra row must refer to a genuinely installed, inactive mod.
        require(leaf == "modlist.txt", "Plugin order changed in test profile: " + leaf);
        qsizetype pos = 0;
        for (const auto& line : actual) {
            if (pos < expected.size() && expected.at(pos) == line) { ++pos; continue; }
            const auto decoded = research::utf8(QByteArray::fromHex(line.toLatin1()));
            require(decoded && decoded->startsWith('-') && research::validPart(decoded->mid(1)) &&
                    !host.enabled.contains(decoded->mid(1)) && folder(join(host.mods, decoded->mid(1))),
                    "Unverified registration in copied profile");
        }
        require(pos == expected.size(), "Original mod order lost in copied profile");
    }
    auto setting = [&](const QString& file, const QString& option, bool expected) {
        const auto p = join(path, file);
        const disk::ReadLock held(p);
        QSettings ini(p, QSettings::IniFormat);
        ini.setFallbacksEnabled(false);
        require(!held.missing() && disk::settingBool(ini.value(option)) == expected &&
                ini.status() == QSettings::NoError, "Profile setting changed: " + option);
    };
    for (const auto* key : {"bSaveOnPause","bSaveOnTravel","bSaveOnWait","bSaveOnRest"})
        setting("skyrimprefs.ini", QString("Main/") + key, false);
    if (!lease.vr())
        for (const auto* file : {"skyrim.ini","skyrimcustom.ini"}) setting(file, "bAlwaysActive", true);
    for (const auto* file : {"skyrim.ini","skyrimcustom.ini","skyrimvr.ini"}) {
        const auto data = optional(join(path, file));
        if (!data) continue;
        for (const auto& row : data->split('\n')) {
            const auto pair = row.split('=');
            if (pair.first().trimmed().toLower() == "slocalsavepath")
                require(pair.size() == 2 && (pair[1].trimmed() == MoSaveAlias || pair[1].trimmed() == localSavePath.toUtf8()),
                        "Unexpected save path in test profile");
        }
    }
}
QJsonObject TestProfile::receipt() const {
    QJsonObject out{{"testProfile", name}, {"originalProfile", original}, {"sourceOrder", donor},
                    {"profileId", directoryPin(identity)}, {"savesId", directoryPin(saves)}};
    if (fixture) out.insert("saveFixture", fixture->receipt());
    if (ownedSaves) out.insert("ownedSaves", ownedSaves->receipt());
    if (screenshots) out.insert("screenshots", screenshots->receipt());
    if (calibration) out.insert("vrCalibration", calibration->receipt());
    if (reduction) reduction->describe(out);
    return out;
}
void TestProfile::discard(const Layout& host, const SaveFixture::Claim& claim, const OwnedSaves::Claim& generated) {
    if (!identity) return;
    require(host.profile == original && host.profile != name && path == join(host.profiles, name), "Profile still active");
    const auto parent = research::LocalFolder(host.profiles);
    {
        const auto directory = parent.child(name);
        verifyId(path, identity);
        if (saves) {
            verifyId(join(path, "saves"), saves);
            if (!fixture && !ownedSaves) require(directory.child("saves").entries().isEmpty(), "Unclaimed saves require review");
        }
        using Entry = bridge::files::OwnedFile;
        std::vector<std::pair<QString, std::unique_ptr<Entry>>> claims;
        QMap<QString, research::FileStamp> documents;
        for (const auto& entry : directory.entries()) {
            if (saves && !entry.redirected && entry.directory && entry.name == "saves") continue;
            const auto leaf = entry.name.toLower();
            require(!entry.directory && !entry.redirected &&
                    (files.contains(leaf) || leaf == "savepath.ini" || leaf == "lockedorder.txt" || leaf == "archives.txt" ||
                     leaf == "skyrimcustom.ini" || (leaf == "initweaks.ini" && generatedTweaks)),
                    "Unknown test profile entry retained: " + entry.name);
            const auto stamp = directory.stamp(entry.name);
            documents.insert(entry.name, stamp);
            claims.emplace_back(entry.name, std::make_unique<Entry>(join(path, entry.name), stamp));
        }
        if (remainingDocuments) {
            require(*remainingDocuments == documents, "Test documents changed during interrupted cleanup");
        } else {
            if (calibration && files.contains("skyrimprefs.ini"))
                calibration->checkPreferences(readFile(join(path, "skyrimprefs.ini")));
            checkSaveBackup(path, localSavePath);
            verifyTweaks();
            remainingDocuments = documents;
        }
        if (fixture) fixture->discard(claim);
        if (ownedSaves) ownedSaves->discard(generated);
        for (const auto& [leaf, file] : claims) {
            file->discard();
            remainingDocuments->remove(leaf);
        }
        if (saves) {
            bridge::files::discardEmpty(join(path, "saves"), *saves);
            saves.reset();
        }
        require(directory.entries().isEmpty(), "New item appeared during test profile cleanup");
    }
    bridge::files::discardEmpty(path, *identity);
    require(!parent.child(name).exists(), "Owned test profile not removed");
    identity.reset();
}

void choose(MOBase::IOrganizer& org, QMainWindow* window, const Change& request, const QString& desired) {
    auto step = request;
    step.op = "profileSelect";
    step.profile = org.profileName();
    step.args = {{"profile", desired}, {RiskKey, RiskValue}};
    if (step.profile == desired) return;
    const auto result = profiles::apply(org, window, step, {});
    require(result.value("applied") == true && org.profileName() == desired, "Profile selection not confirmed");
}
}
