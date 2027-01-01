#include "managed_profile.h"
#include "profile_actions.h"
#include "guarded_file.h"
#include <algorithm>
#include <vector>
#include "host_files.h"
#include "text.h"
#include <QDir>
#include <QFile>
#include <QMainWindow>
#include <imoinfo.h>

namespace bridge::environment {
namespace {
using namespace research;
QByteArray projectMods(const QByteArray& input, bool virtualVr) {
    if (!virtualVr) return input;
    static const auto excluded = [] {
        QSet<QString> names;
        for (const auto* first : {"opencomposite", "open composite"})
            for (const auto* last : {"", " - no grip ready weapon"})
                names.insert(QString::fromLatin1(first) + " unleashed for skyrim vr" + last);
        return names;
    }();
    // Change only the leading marker. The saved list can mix CR, LF and
    // CRLF, with a BOM on the first active row and no final line break.
    auto result = input;
    const QByteArrayView bytes(input);
    for (qsizetype start = input.startsWith("\xef\xbb\xbf") ? 3 : 0; start < bytes.size();) {
        auto end = start;
        while (end < bytes.size() && bytes[end] != '\r' && bytes[end] != '\n') ++end;
        if (bytes[start] == '+') {
            const auto name = utf8(bytes.sliced(start + 1, end - start - 1), false);
            require(name.has_value(), "Invalid UTF-8 mod name");
            if (excluded.contains(folded(*name))) result[start] = '-';
        }
        start = end + 1;
    }
    return result;
}

QList<QByteArray> orderRows(QByteArray data) {
    if (data.startsWith("\xef\xbb\xbf")) data.remove(0, 3);
    QList<QByteArray> result;
    for (const auto& line : data.replace('\r', '\n').split('\n')) {
        const auto text = line.trimmed();
        if (!text.isEmpty() && !text.startsWith('#')) result.append(text);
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
    (void)activeMods(inputs.value("modlist.txt"));
    projectPreferences(inputs, host, lease);
    if (selection) {
        require(!lease.vr() && hashes == donor, "A reduced SE profile requires all three source order hashes");
        reduction = Reduction::apply(inputs, *selection, donor, primary);
    } else inputs["modlist.txt"] = projectMods(inputs.value("modlist.txt"), lease.virtualVr());
    for (const auto& leaf : donor.keys()) projected.insert(leaf, orderRows(inputs.value(leaf)));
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

void TestProfile::prepareSaves(const Layout& host, const QString& devbenchSha256) {
    require(saves && !fixture && !ownedSaves, "New saves require an isolated profile without a fixture");
    ownedSaves = OwnedSaves::create(host, name, join(path, "saves"), *saves, devbenchSha256);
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

LaunchedPluginList TestProfile::pinPlugins(const Proof& prepared) const {
    const LocalFolder folder(path);
    require(identity && folder.id() == *identity, "Managed profile directory changed before launch");
    const auto hash = prepared.evidence.value("profileOrder").toObject().value("plugins.txt").toString();
    const auto stamp = folder.stamp("plugins.txt");
    require(stamp.regular && hash.size() == 64, "Missing prepared plugin list");
    return {path, *identity, stamp, hash};
}

void LaunchedPluginList::verify() const {
    const LocalFolder folder(directory);
    require(folder.id() == owner, "Managed profile directory changed after launch");
    const auto path = childPath(directory, "plugins.txt");
    const disk::ReadLock held(folder, "plugins.txt");
    require(!held.missing() && research::sha256(readFile(path)) == sha256,
            "Unexpected change to plugins.txt in the launched profile");
}

QString LaunchedPluginList::returnAfterExit(qint64 born, qint64 exited) const {
    // Skyrim may recreate plugins.txt with its own two comment lines and
    // LF line endings. Only reverse that exact transformation. The prior
    // SHA covers every byte, including order, disabled rows and all flags.
    const LocalFolder folder(directory);
    require(folder.id() == owner, "Managed profile directory changed after launch");
    const auto path = childPath(directory, "plugins.txt");
    const auto current = folder.stamp("plugins.txt");
    require(current.regular && current.size >= 0 && current.size <= (8 << 20) && linkCount(path) == 1,
            "Unexpected plugin list file after launch");
    QByteArray raw;
    const auto digest = verifiedDigest(path, current, QDeadlineTimer(30000), &raw);
    if (digest == sha256) return {};
    const bool same = current.id == before.id && current.created == before.created;
    if (born <= 0 || exited <= born || current.modified < born || current.modified > exited ||
        (!same && (current.created < born || current.created > current.modified))) return {};
    static const QByteArray game =
        "# This file is used by Skyrim to keep track of your downloaded content.\n"
        "# Please do not modify this file.\n";
    if (!raw.startsWith(game) || raw.contains('\r') || !raw.endsWith('\n')) return {};
    auto restored = raw.sliced(game.size());
    restored.replace("\n", "\r\n").prepend("# This file was automatically generated by Mod Organizer.\r\n");
    if (research::sha256(restored) != sha256) return {};
    files::Guard changed(path, current, digest);
    const auto id = changed.replace(restored);
    verify();
    require(folder.stamp("plugins.txt").id == id, "Restored plugin list was replaced");
    return digest;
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
    if (activationHand) checkWandSource(host);
}
void TestProfile::checkActiveMods(const QStringList& highestFirst) const {
    require(std::equal(originalMods.crbegin(), originalMods.crend(), highestFirst.cbegin(), highestFirst.cend()),
            "Active mods or their priorities differ from the prepared profile");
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
        if (fixture) fixture->check();
        else if (ownedSaves) ownedSaves->check();
        else require(research::children(join(path, "saves")).isEmpty(), "Unexpected saves in new profile");
    }
    checkSaveBackup(path, localSavePath);
    const auto flags = disk::profileFlags(host.profiles, name);
    require(flags.value("localSaves") == true && flags.value("localSettings") == true, "Profile is not isolated");
    const QSet<QString> enabled(host.enabled.cbegin(), host.enabled.cend());
    for (const auto& title : originalMods)
        require(enabled.contains(title), "Enabled source mod unavailable in MO2: " + title);
    for (auto it = projected.cbegin(); it != projected.cend(); ++it) {
        const auto& leaf = it.key();
        const auto& expected = it.value();
        const auto raw = readFile(join(path, leaf));
        if (leaf == "modlist.txt")
            require(originalMods == activeMods(raw), "Enabled profile mods changed");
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
            const auto decoded = research::utf8(line);
            require(decoded && decoded->startsWith('-') && research::validPart(decoded->mid(1)) &&
                    !enabled.contains(decoded->mid(1)) && folder(join(host.mods, decoded->mid(1))),
                    "Unverified registration in copied profile");
        }
        require(pos == expected.size(), "Original mod order lost in copied profile");
    }
    verifyPreferences(lease, beforeRun);
}
QJsonObject TestProfile::receipt() const {
    QJsonObject out{{"testProfile", name}, {"originalProfile", original}, {"sourceOrder", donor},
                    {"profileId", directoryPin(identity)}, {"savesId", directoryPin(saves)}};
    if (fixture) out.insert("saveFixture", fixture->receipt());
    if (ownedSaves) out.insert("ownedSaves", ownedSaves->receipt());
    if (screenshots) out.insert("screenshots", screenshots->receipt());
    if (calibration) out.insert("vrCalibration", calibration->receipt());
    if (activationHand)
        out.insert("activationHandStartupFixture", QJsonObject{
            {"setting", "bActivateWithBothWands:VRInput"}, {"value", true},
            {"sourceVerified", true}, {"preferencesVerified", true}, {"files", wandInputs}});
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
            if (files.contains("skyrimprefs.ini") && (!activationHand || files.contains("skyrim.ini")))
                verifyOverrideReturn();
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
