#include "program_settings.h"
#include "host_files.h"
#include "text.h"
#include "request_values.h"
#include <QSettings>
#include <QFileInfo>

namespace bridge::programs {
namespace {
using Values = QMap<QString, QVariant>;
using input::invalid;

Values read(QSettings& ini, const QString& title) {
    Values result;
    for (const auto& key : ini.allKeys()) {
        const auto group = key.section('/', 0, 0);
        const auto name = key.section('/', 1, 1);
        if (group != "custom_overwrites" && group != "forced_libraries") continue;
        if (research::folded(name) != research::folded(title)) continue;
        const auto suffix = key.section('/', 2);
        if (name != title || (group == "custom_overwrites" && !suffix.isEmpty()))
            invalid("Ambiguous profile settings");
        result.insert(group + '/' + suffix, ini.value(key));
    }
    if (ini.status() != QSettings::NoError) invalid("Unreadable program settings");
    return result;
}

void write(const QString& path, const QString& title, const Values& expected, const Values& desired) {
    const research::LocalFolder folder(path.section('\\', 0, -2));
    disk::checkProfileFile(path);
    QSettings ini(path, QSettings::IniFormat);
    ini.setFallbacksEnabled(false);
    ini.sync();
    const auto current = read(ini, title);
    if (current == desired) return;
    if (current != expected || !ini.isWritable())
        throw std::runtime_error("Profile changed during program migration");
    for (const auto* group : {"custom_overwrites/", "forced_libraries/"}) ini.remove(group + title);
    for (auto it = desired.begin(); it != desired.end(); ++it) {
        auto key = it.key().section('/', 0, 0) + '/' + title;
        const auto suffix = it.key().section('/', 1);
        if (!suffix.isEmpty()) key += '/' + suffix;
        ini.setValue(key, it.value());
    }
    ini.sync();
    if (read(ini, title) != desired) throw std::runtime_error("Profile migration not confirmed");
}
}

bool flushProfile(const QString& path) {
    try {
        const research::LocalFolder folder(research::localPath(QFileInfo(path).absolutePath()));
        disk::checkProfileFile(path);
        QSettings settings(path, QSettings::IniFormat);
        settings.setFallbacksEnabled(false);
        settings.sync();
        return settings.status() == QSettings::NoError;
    } catch (...) { return false; }
}

Migration::Migration(const QString& profiles, const QString& title, const QString& replacement)
    : from(title), to(replacement) {
    const research::LocalFolder root(research::localPath(profiles));
    for (const auto& item : root.entries()) {
        if (!item.directory) continue;
        if (item.redirected) invalid("Cannot confirm settings in a redirected profile");
        const auto file = research::childPath(root.child(item.name).path(), "settings.ini");
        Values values;
        {
            const disk::ReadSettings pin(file);
            if (pin.missing()) continue;
            QSettings ini(file, QSettings::IniFormat);
            ini.setFallbacksEnabled(false);
            if (!read(ini, to).isEmpty()) invalid("Destination profile settings exist: " + item.name);
            values = read(ini, from);
        }
        if (values.isEmpty()) continue;
        if (!QSettings(file, QSettings::IniFormat).isWritable()) invalid("Cannot migrate profile: " + item.name);
        changes.append({file, std::move(values)});
    }
}

bool Migration::commit(const std::function<bool()>& apply) const {
    qsizetype staged = 0;
    bool accepted = false;
    auto revert = [&] {
        while (staged > 0) {
            const auto& item = changes.at(--staged);
            write(item.path, to, item.before, {});
        }
    };
    try {
        for (const auto& item : changes) {
            write(item.path, to, {}, item.before);
            ++staged;
        }
        accepted = apply();
    } catch (...) {
        revert();
        throw;
    }
    if (!accepted) { revert(); return false; }
    for (const auto& item : changes) {
        write(item.path, to, {}, item.before);
        write(item.path, from, item.before, {});
    }
    return true;
}
}
