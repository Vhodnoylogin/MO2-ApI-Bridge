#include "managed_profile.h"
#include "game_preferences.h"
#include "host_files.h"
#include <vector>
#include <QUrl>

namespace bridge::environment {
namespace {
const QString MoSaveAlias = "__MO_Saves\\";
using Overrides = QMap<QString, QString>;
const Overrides AutoSaves{{"bSaveOnPause", "0"}, {"bSaveOnTravel", "0"}, {"bSaveOnWait", "0"}, {"bSaveOnRest", "0"}};
const QStringList WandFiles{"skyrim.ini", "skyrimprefs.ini"};

using ReadLocks = std::vector<std::unique_ptr<disk::ReadLock>>;
QMap<QString, QByteArray> readPreferences(const QString& path, ReadLocks* locks = nullptr) {
    QMap<QString, QByteArray> inputs;
    for (const auto& leaf : GameIni) {
        const auto file = join(path, leaf);
        if (locks) {
            locks->push_back(std::make_unique<disk::ReadLock>(file));
            if (!locks->back()->missing()) inputs.insert(leaf, readFile(file));
        } else if (const auto raw = optional(file)) inputs.insert(leaf, *raw);
    }
    return inputs;
}

void verifyIsolation(const QMap<QString, QByteArray>& inputs, const Lease& lease, const QString& localSavePath) {
    // QSettings collapses repeated keys, interprets backslashes and misses
    // overrides outside Main. Inspect every relevant game assignment.
    static const auto autoKeys = [] {
        QSet<QString> keys;
        for (const auto& key : AutoSaves.keys()) keys.insert(key.toLower());
        return keys;
    }();
    for (const auto& leaf : GameIni) {
        QSet<QString> seen;
        gamePreferences(inputs.value(leaf), [](const QString&) {},
          [&](const QString& section, const QString& key, QStringView value) {
            if (autoKeys.contains(key)) {
                require(value == u"0" || value.compare(u"false", Qt::CaseInsensitive) == 0,
                        "Autosaves enabled or ambiguous in " + leaf + ": " + key);
            } else if (key == "slocalsavepath") {
                require(section == "general" && (value == MoSaveAlias || value == localSavePath),
                        "Unexpected save path in " + leaf);
            } else if (key == "busemygamesdirectory" || (!lease.vr() && key == "balwaysactive")) {
                require(section == "general" && (value == u"1" || value.compare(u"true", Qt::CaseInsensitive) == 0),
                        "Profile setting changed in " + leaf + ": " + key);
            } else return;
            const auto id = section + '/' + key;
            require(!seen.contains(id), "Duplicate profile setting in " + leaf + ": " + key);
            seen.insert(id);
        }, PreferenceEncoding::AsciiControls);
        if (leaf == "skyrimprefs.ini")
            for (const auto& key : autoKeys)
                require(seen.contains("main/" + key), "Missing autosave setting: " + key);
        if (!lease.vr() && (leaf == "skyrim.ini" || leaf == "skyrimcustom.ini"))
            require(seen.contains("general/balwaysactive"), "Missing bAlwaysActive in " + leaf);
    }
}

void verifyWands(const QMap<QString, QByteArray>& inputs) {
    for (const auto& leaf : GameIni) {
        const bool required = WandFiles.contains(leaf);
        bool sectionSeen = false, found = false;
        gamePreferences(inputs.value(leaf), [&](const QString& section) {
            if (section != "vrinput") return;
            require(!sectionSeen, "Duplicate VRInput section");
            sectionSeen = true;
        }, [&](const QString& section, const QString& key, QStringView value) {
            if (key != "bactivatewithbothwands") return;
            require(!found && section == "vrinput" && value == u"1",
                    "Conflicting or ambiguous wand activation setting");
            found = true;
        });
        require(!required || found, "Missing wand activation setting");
    }
}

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
}

void TestProfile::projectPreferences(QMap<QString, QByteArray>& inputs, const Layout& host, const Lease& lease) {
    if (activationHand) {
        require(lease.virtualVr() && wandInputs.isEmpty(), "Expected a new virtual VR profile");
        for (const auto& leaf : WandFiles) {
            wandInputs.append(QJsonObject{{"name", leaf}, {"sourcePresent", inputs.contains(leaf)},
                                          {"sourceSha256", research::sha256(inputs.value(leaf))}});
        }
    }
    inputs["settings.ini"] = settings(inputs.value("settings.ini"), {{"LocalSaves","true"}, {"LocalSettings","true"}});
    if (host.managers.value(Watchdog) == true) inputs["settings.ini"] = detachWatchdog(inputs.value("settings.ini"));
    if (calibration) {
        require(lease.virtualVr(), "Calibration requires a virtual VR profile");
        calibration->remember(inputs);
    }
    if (screenshots) screenshots->checkSettings(inputs, false);
    auto& preferences = inputs["skyrimprefs.ini"];
    preferences = settings(preferences, AutoSaves, "Main");
    if (screenshots) preferences = settings(preferences, screenshots->settings(), "Display");
    if (calibration) preferences = settings(preferences, calibration->settings(), "VR");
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
    if (activationHand) {
        for (qsizetype i = 0; i < wandInputs.size(); ++i) {
            auto entry = wandInputs.at(i).toObject();
            auto& raw = inputs[entry.value("name").toString()];
            raw = settings(raw, {{"bActivateWithBothWands", "1"}}, "VRInput");
            entry.insert("preparedSha256", research::sha256(raw));
            wandInputs[i] = entry;
        }
        verifyWands(inputs);
    }
    verifyIsolation(inputs, lease, localSavePath);
    if (calibration) calibration->record(inputs.value("skyrimprefs.ini"));
    if (screenshots) screenshots->checkSettings(inputs, true);
}

void TestProfile::checkWandSource(const Layout& host) const {
    const auto donor = profilePath(host, sourceName);
    require(wandInputs.size() == WandFiles.size(), "Missing activation fixture inputs");
    for (const auto& row : wandInputs) {
        const auto entry = row.toObject();
        const auto raw = optional(join(donor, entry.value("name").toString()));
        require(entry.value("sourcePresent") == raw.has_value() &&
                entry.value("sourceSha256") == research::sha256(raw.value_or(QByteArray{})),
                "Activation fixture source changed");
    }
}

void TestProfile::checkOverrides(const QMap<QString, QByteArray>& inputs) const {
    if (activationHand) verifyWands(inputs);
    if (screenshots) screenshots->checkSettings(inputs, true);
    if (calibration) calibration->checkPreferences(inputs.value("skyrimprefs.ini"));
}

void TestProfile::verifyOverrideReturn() const {
    if (screenshots || activationHand || calibration) checkOverrides(readPreferences(path));
}

void TestProfile::verifyPreferences(const Lease& lease, bool beforeRun) const {
    // Hold all five inputs across verification. During discard the caller
    // already owns exclusive file claims and cannot reopen a read lock.
    ReadLocks held;
    const auto inputs = readPreferences(path, &held);
    verifyIsolation(inputs, lease, localSavePath);
    if (beforeRun) checkOverrides(inputs);
}
}
