#include "saved_layout.h"
#include "local_input.h"
#include "text.h"
#include <QHash>
#include <stdexcept>

namespace research {
namespace {
int hex(char c) {
    if (c >= '0' && c <= '9') return c - '0';
    if (c >= 'A' && c <= 'F') return c - 'A' + 10;
    if (c >= 'a' && c <= 'f') return c - 'a' + 10;
    return -1;
}

}

QString decodeSetting(QString value) {
    if (value.startsWith('"') && value.endsWith('"')) value = value.sliced(1, qMax<qsizetype>(0, value.size()-2));
    if (value.startsWith("@ByteArray(") && value.endsWith(')')) {
        value = value.mid(11, value.size() - 12);
        if (value.contains("\\x")) {
            const auto input = value.toUtf8();
            QByteArray bytes;
            for (qsizetype i = 0; i < input.size(); ++i) {
                if (input[i] == '\\' && i + 1 < input.size()) {
                    const char next = input[i + 1];
                    if (next == '\\' || next == '"') ++i;
                    else if (next == 'x' && i + 2 < input.size() && hex(input[i + 2]) >= 0) {
                        i += 2;
                        int n = hex(input[i]);
                        if (i + 1 < input.size() && hex(input[i + 1]) >= 0)
                            n = 16 * n + hex(input[++i]);
                        bytes.append(static_cast<char>(n));
                        continue;
                    }
                }
                bytes.append(input[i]);
            }
            if (auto decoded = utf8(bytes, false)) return *decoded;
            throw std::runtime_error("Invalid UTF-8 in ModOrganizer.ini");
        }
    }
    return value.replace("\\\\", "\\");
}

namespace {
// Parse a byte snapshot, never open QSettings on the instance. Keep only
// the fields used by the saved report, with no interpolation or side effects.
class Settings {
    using Values = QHash<QString, QString>;
    QHash<QString, Values> data;
    static bool wanted(const QString& section, const QString& key) {
        if (section != "General" && section != "Settings" && section != "DEFAULT") return false;
        return key == "gamename" || key == "gamepath" || key == "selected_profile" ||
               key == "base_directory" || key == "profiles_directory" || key == "mod_directory" ||
               key == "overwrite_directory" || key == "download_directory";
    }
public:
    explicit Settings(const QByteArray& raw) {
        const auto text = utf8(raw);
        if (!text) throw std::runtime_error("Invalid UTF-8 in ModOrganizer.ini");
        QString section, key;
        qsizetype indent = 0;
        for (const auto& line : text->split('\n')) {
            const auto value = line.trimmed();
            const bool keep = wanted(section, key);
            if (value.isEmpty()) {
                if (keep) data[section][key] += '\n';
                continue;
            }
            if (value.startsWith(';') || value.startsWith('#')) continue;
            const auto offset = line.indexOf(value.front());
            if (!key.isEmpty() && offset > indent) {
                if (keep) data[section][key] += '\n' + value;
                continue;
            }
            indent = offset;
            if (value.startsWith('[') && value.lastIndexOf(']') > 1) {
                section = value.mid(1, value.lastIndexOf(']') - 1);
                key.clear();
                continue;
            }
            const auto equals = value.indexOf('=');
            if (section.isEmpty() || equals <= 0) throw std::runtime_error("Invalid ModOrganizer.ini");
            key = value.left(equals).trimmed().toLower();
            if (wanted(section, key)) data[section][key] = value.mid(equals + 1).trimmed();
        }
    }

    QString get(const QString& section, const QString& key) const {
        return decodeSetting(data.value(section).value(key, data.value("DEFAULT").value(key)).trimmed());
    }
};
}

QJsonObject savedLayout(const QString& instance) {
    const auto root = localPath(instance);
    const auto raw = readRequired(childPath(root, "ModOrganizer.ini"));
    Settings settings(raw);
    auto base = settings.get("Settings", "base_directory");
    base = base.isEmpty() ? root : localPath(base.replace("%BASE_DIR%", root));
    QJsonObject paths{{"instance", root}, {"base", base}};
    for (const auto& [key, dir] : {std::pair{"profiles_directory", "profiles"},
                                   {"mod_directory", "mods"}, {"overwrite_directory", "overwrite"},
                                   {"download_directory", "downloads"}}) {
        auto value = settings.get("Settings", key);
        if (value.isEmpty()) value = dir;
        paths.insert(dir, localPath(value.replace("%BASE_DIR%", base), base));
    }
    const auto game = settings.get("General", "gamepath");
    if (!game.isEmpty()) paths.insert("game", localPath(game));
    return {{"paths", paths}, {"iniSha256", sha256(raw)}, {"game", settings.get("General", "gamename")},
            {"selectedProfile", settings.get("General", "selected_profile")}};
}

void verifyRoots(const QJsonObject& paths, const QJsonObject& expected) {
    for (auto it = expected.begin(); it != expected.end(); ++it) {
        const auto path = paths.value(it.key());
        if (!path.isString() || !it.value().isString() ||
            path.toString().compare(localPath(it.value().toString()), Qt::CaseInsensitive))
            throw std::runtime_error("Saved paths differ from the active MO2 instance");
    }
}
}
