#include "programs.h"
#include "host_files.h"
#include <imoinfo.h>
#include <iplugingame.h>
#include <QApplication>
#include <QComboBox>
#include <QDir>
#include <QFileInfo>
#include <QMainWindow>
#include <QSettings>

namespace bridge::programs {
namespace {
struct Entries {
    QJsonArray rows;
    QSet<QString> known;
    QStringList visible;

    bool add(QJsonObject row) {
        const auto title = row.value("title").toString();
        if (title.isEmpty() || known.contains(title)) return false;
        if (!row.value("hidden").toBool()) visible.append(title);
        known.insert(title);
        rows.append(row);
        return true;
    }
};

bool readList(Entries& out, const QString& file) {
    if (file.isEmpty()) return false;
    try {
        const disk::ReadSettings pin(file);
        if (pin.missing()) return false;
        QSettings ini(file, QSettings::IniFormat);
        ini.setFallbacksEnabled(false);
        Entries saved;
        const int size = ini.beginReadArray("customExecutables");
        if (size < 0 || size > 65535) return false;
        for (int i = 0; i < size; ++i) {
            ini.setArrayIndex(i);
            if (!saved.add({{"source", "settings"}, {"title", ini.value("title").toString()},
                {"binary", ini.value("binary").toString()}, {"arguments", ini.value("arguments").toString()},
                {"cwd", ini.value("workingDirectory").toString()}, {"steamAppID", ini.value("steamAppID").toString()},
                {"hidden", ini.value("hide").toBool()}, {"toolbar", ini.value("toolbar").toBool()},
                {"ownIcon", ini.value("ownicon").toBool()}})) return false;
        }
        ini.endArray();
        if (ini.status() != QSettings::NoError) return false;
        out = std::move(saved);
        return true;
    } catch (const std::exception&) { return false; }
}

void attachSettings(QJsonArray& rows, const QString& path) {
    if (path.isEmpty()) return;
    try {
        const disk::ReadSettings pin(path);
        if (pin.missing()) return;
        QSettings ini(path, QSettings::IniFormat);
        ini.setFallbacksEnabled(false);
        for (qsizetype i = 0; i < rows.size(); ++i) {
            auto row = rows.at(i).toObject();
            const auto name = row.value("title").toString();
            if (name.contains('/') || name.contains('\\')) continue;
            row.insert("customOverwrite", ini.value("custom_overwrites/" + name, "").toString());
            row.insert("forcedLibrariesEnabled", ini.value("forced_libraries/" + name + "/enabled", true).toBool());
            if (ini.status() == QSettings::NoError) rows.replace(i, row);
        }
    } catch (const std::exception&) {} // Unreadable is different from no configured output.
}

bool matches(const QJsonArray& edited, const QJsonArray& saved) {
    if (edited.size() != saved.size()) return false;
    for (qsizetype i = 0; i < edited.size(); ++i) {
        const auto a = edited.at(i).toObject(), b = saved.at(i).toObject();
        for (const auto* key : {"title", "arguments", "steamAppID", "hidden", "ownIcon"})
            if (a.value(key) != b.value(key)) return false;
        for (const auto* key : {"binary", "cwd"})
            if (QDir::toNativeSeparators(a.value(key).toString()).compare(
                QDir::toNativeSeparators(b.value(key).toString()), Qt::CaseInsensitive)) return false;
    }
    return true;
}

QJsonValue exists(const QString& path, bool directory) {
    if (path.isEmpty() || !QDir::isAbsolutePath(path)) return QJsonValue::Null;
    const auto local = QDir::fromNativeSeparators(path);
    if (local.startsWith("//") || !local.mid(1).startsWith(":/")) return QJsonValue::Null;
    const QFileInfo file(local);
    return directory ? file.isDir() : file.isFile();
}
}

Sample capture(MOBase::IOrganizer& host, QMainWindow* window) {
    Sample sample;
    if (window && window->property(EditCache).isValid()) sample.recent = window->property(EditCache).toJsonArray();
    const auto data = qApp->property("dataPath").toString();
    if (!data.isEmpty()) sample.instance = QDir(data).filePath("ModOrganizer.ini");
    sample.profile = host.profileName();
    if (!host.profilePath().isEmpty()) sample.settings = QDir(host.profilePath()).filePath("settings.ini");
    if (auto* combo = window ? window->findChild<QComboBox*>("executablesListBox") : nullptr) {
        auto& titles = sample.menu.emplace();
        // The first item opens MO2's editor.
        for (int i = 1; i < combo->count(); ++i) titles.append(combo->itemText(i));
        if (combo->currentIndex() > 0 && titles.count(combo->currentText()) == 1) sample.selected = combo->currentText();
    }
    const auto* game = host.managedGame();
    if (!game) return sample;
    sample.game = game->gameDirectory().absolutePath();
    for (const auto& exe : game->executables()) {
        if (exe.isValid()) sample.defaults.append(QJsonObject{{"title", exe.title()}, {"source", "game"},
            {"binary", exe.binary().filePath()}, {"arguments", exe.arguments().join(' ')},
            {"cwd", exe.workingDirectory().path()}, {"steamAppID", exe.steamAppID()},
            {"hidden", false}, {"toolbar", false}, {"ownIcon", true}});
    }
    if (sample.menu && sample.menu->contains("Explore Virtual Folder")) {
        const auto folder = QCoreApplication::applicationDirPath() + "\\explorer++";
        sample.defaults.append(QJsonObject{{"title", "Explore Virtual Folder"}, {"source", "mo2"},
            {"binary", folder + "\\Explorer++.exe"},
            {"arguments", '"' + QDir::toNativeSeparators(game->dataDirectory().absolutePath()) + '"'},
            {"cwd", folder}, {"steamAppID", ""}, {"hidden", false}, {"toolbar", false}, {"ownIcon", true}});
    }
    return sample;
}

QJsonObject Sample::read(const QJsonArray* edited) const {
    if (!edited && recent) edited = &*recent;
    Entries entries;
    const bool available = readList(entries, instance);
    for (const auto& row : defaults) entries.add(row.toObject());
    const bool inMemory = edited && !matches(*edited, entries.rows);
    if (inMemory) {
        entries = {};
        for (const auto& value : *edited) {
            auto row = value.toObject();
            row.insert("source", "editor");
            entries.add(row);
        }
    }
    const bool consistent = (available || inMemory) && menu && *menu == entries.visible;
    const bool identified = !selected.isEmpty() && entries.visible.contains(selected);
    QSet<QString> visible;
    if (menu) for (const auto& title : *menu) {
        visible.insert(title);
        entries.add({{"title", title}, {"source", "menu"}, {"hidden", false}});
    }
    auto& rows = entries.rows;
    for (qsizetype i = 0; i < rows.size(); ++i) {
        auto row = rows.at(i).toObject();
        row.insert("visible", menu ? QJsonValue(visible.contains(row.value("title").toString())) : QJsonValue::Null);
        row.insert("customOverwrite", QJsonValue::Null);
        row.insert("forcedLibrariesEnabled", QJsonValue::Null);
        rows.replace(i, row);
    }
    attachSettings(rows, settings);
    return {{"profile", profile}, {"programs", rows}, {"gameDirectory", game.isEmpty() ? QJsonValue::Null : QJsonValue(game)},
            {"settingsAvailable", available}, {"menuMatches", consistent},
            {"selectedProgram", identified ? QJsonValue(selected) : QJsonValue::Null}};
}

QJsonObject preview(QJsonObject request, const QJsonObject& catalog, const QJsonValue& blocked) {
    const auto binary = request.value("binary").toString();
    const bool path = binary.contains('/') || binary.contains('\\');
    QString target;
    if (path) {
        const auto root = catalog.value("gameDirectory").toString();
        if (QDir::isAbsolutePath(binary) || !root.isEmpty())
            target = QDir::toNativeSeparators(QDir::cleanPath(QDir(root).filePath(binary)));
    }
    QJsonObject program;
    const auto local = QDir::fromNativeSeparators(target);
    for (const auto& item : catalog.value("programs").toArray()) {
        const auto row = item.toObject();
        const auto executable = row.value("binary").toString();
        if (path ? (!target.isEmpty() && !executable.isEmpty() && !local.startsWith("//") &&
                    !QDir::fromNativeSeparators(executable).startsWith("//") && QFileInfo(executable) == QFileInfo(target))
                 : row.value("title") == binary) {
            program = row;
            break;
        }
    }
    if (!path) target = program.value("binary").toString();
    const auto cwd = request.value("cwd").toString();
    const auto args = request.value("args").toArray();
    const bool inherit = !path && args.isEmpty();
    const auto nullable = [](QJsonValue v) { return v.isUndefined() ? QJsonValue::Null : v; };
    const auto directory = !cwd.isEmpty() ? QJsonValue(cwd) :
        path ? (target.isEmpty() ? QJsonValue(QJsonValue::Null) : QJsonValue(QDir::toNativeSeparators(QFileInfo(target).path()))) :
        nullable(program.value("cwd"));
    QStringList text;
    for (const auto& arg : args) text.append(arg.toString());
    request.insert("started", false);
    request.insert("blocked", blocked);
    request.insert("profile", catalog.value("profile"));
    request.insert("menuMatches", catalog.value("menuMatches"));
    request.insert("mode", path ? "path" : "title");
    request.insert("program", program.isEmpty() ? QJsonValue::Null : QJsonValue(program));
    request.insert("mayInheritArguments", inherit);
    request.insert("effectiveArguments", inherit ? nullable(program.value("arguments")) : QJsonValue(text.join(' ')));
    request.insert("effectiveBinary", path ? (target.isEmpty() ? QJsonValue(QJsonValue::Null) : QJsonValue(target))
                                           : nullable(program.value("binary")));
    request.insert("effectiveCwd", directory);
    request.insert("binaryExists", exists(target, false));
    request.insert("cwdExists", exists(directory.toString(), true));
    request.insert("targetVerified", false);
    return request;
}
}
