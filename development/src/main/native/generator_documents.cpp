#include "generator_inputs.h"
#include "saved_layout.h"
#include <QJsonDocument>
#include <QSet>
#include <stdexcept>

namespace research {
namespace {
[[noreturn]] void invalid(const QString& reason) { throw std::runtime_error(reason.toStdString()); }

struct Section {
    QStringList order;
    QHash<QString, QString> values;
};

Section settingsSection(const QByteArray& bytes, const QString& wanted, bool strict) {
    const auto raw = utf8(bytes);
    if (!raw) invalid("Invalid UTF-8 in settings");
    Section result;
    QSet<QString> sections, options;
    QString section, key;
    qsizetype indent = 0;
    for (const auto& line : raw->split('\n')) {
        const auto text = line.trimmed();
        if (text.startsWith(';') || text.startsWith('#')) continue;
        if (text.isEmpty()) {
            if (section == wanted && !key.isEmpty()) result.values[key] += '\n';
            continue;
        }
        const auto offset = line.indexOf(text.front());
        if (!key.isEmpty() && offset > indent) {
            if (section == wanted) result.values[key] += '\n' + text;
            continue;
        }
        indent = offset;
        if (text.startsWith('[') && text.lastIndexOf(']') > 1) {
            section = text.mid(1, text.lastIndexOf(']') - 1);
            if (strict && sections.contains(section)) invalid("Duplicate section");
            sections.insert(section);
            options.clear();
            key.clear();
            continue;
        }
        const auto equals = text.indexOf('=');
        if (section.isEmpty() || equals < 1) invalid("Invalid settings entry");
        if (section == "DEFAULT") invalid("Unexpected inherited settings");
        key = text.left(equals).trimmed();
        if (strict && options.contains(key)) invalid("Duplicate field");
        options.insert(key);
        if (section != wanted) continue;
        if (!result.values.contains(key)) result.order.append(key);
        result.values.insert(key, text.mid(equals + 1).trimmed());
    }
    Section decoded;
    for (const auto& option : std::as_const(result.order)) {
        const auto name = utf8(QByteArray::fromPercentEncoding(option.toUtf8()), false);
        if (!name) invalid("Invalid UTF-8 in option name");
        if (decoded.values.contains(*name)) invalid("Duplicate field");
        decoded.order << *name;
        decoded.values.insert(*name, decodeSetting(result.values.value(option).trimmed()));
    }
    return decoded;
}

// Qt validates JSON grammar and values, but merges duplicate names and sorts
// object members. Inspect only key tokens in the validated byte stream.
void checkKeys(const QByteArray& bytes, QStringList* order, bool scene) {
    QList<QSet<QString>> stack;
    for (qsizetype i = 0; i < bytes.size(); ++i) {
        const auto c = bytes.at(i);
        if (c == '{') stack.append(QSet<QString>{});
        else if (c == '}') stack.removeLast();
        else if (c == '"') {
            const auto first = i;
            bool escaped = false;
            while (++i < bytes.size() && bytes.at(i) != '"') {
                if (bytes.at(i) == '\\') {
                    escaped = true;
                    ++i;
                }
            }
            auto j = i + 1;
            while (j < bytes.size() && bytes.at(j) <= 32) ++j;
            if (j >= bytes.size() || bytes.at(j) != ':' || stack.isEmpty()) continue;
            const auto key = escaped ?
                QJsonDocument::fromJson('[' + bytes.mid(first, i - first + 1) + ']').array().at(0).toString() :
                QString::fromUtf8(bytes.constData() + first + 1, i - first - 1);
            if (scene && key != "speeds" && key != "animation") continue;
            if (stack.last().contains(key))
                invalid(scene ? "Duplicate OStim field: " + key : QString("Duplicate field"));
            stack.last().insert(key);
            if (order && stack.size() == 1) order->append(key);
        }
    }
}
}

QJsonValue GeneratorEvidence::json(const QString& file, QStringList* keys, bool scene) {
    const auto raw = read(file);
    if (!raw) return {};
    QJsonParseError error;
    const auto doc = QJsonDocument::fromJson(*raw, &error);
    if (doc.isNull()) {
        issue(file, error.errorString() + " at byte " + QString::number(error.offset));
        return {};
    }
    try {
        checkKeys(*raw, keys, scene);
    } catch (const std::runtime_error& e) {
        if (keys) keys->clear();
        issue(file, QString::fromUtf8(e.what()));
        return {};
    }
    return doc.isObject() ? QJsonValue(doc.object()) : QJsonValue(doc.array());
}

QJsonObject GeneratorEvidence::settings() {
    const auto roots = saved.value("paths").toObject();
    const auto dir = childPath(roots.value("profiles").toString(), profile.name);
    const auto modlist = record.value("documents").toObject().value("modlist.txt").toObject();
    if (!validPart(profile.name) || modlist.value("path") != childPath(dir, "modlist.txt"))
        invalid("Order document outside the saved profile");
    const auto file = childPath(dir, "settings.ini");
    const auto raw = read(file, true);
    QString status = docs.at(docOffsets.value(file)).toObject().value("status").toString();
    QJsonArray targets;
    if (raw) {
        try {
            const auto options = settingsSection(*raw, "custom_overwrites", true);
            QHash<QString, QString> mods;
            for (const auto& item : layers) {
                if (item.value("kind") != "mod") continue;
                const auto enabled = item.value("enabled");
                mods.insert(folded(item.value("name").toString()),
                            enabled.isNull() ? "unlisted" : enabled.toBool() ? "active" : "disabled");
            }
            for (const auto& item : std::as_const(alternatives)) {
                const auto entry = item.toObject();
                const auto name = folded(entry.value("mod").toString());
                if (entry.value("reason") == "redirected" && !mods.contains(name)) mods.insert(name, "disabled");
            }
            for (const auto& tool : options.order) {
                const auto target = options.values.value(tool);
                auto state = mods.value(folded(target), projectionComplete ? "missing" : "unknown");
                if (!validPart(target)) {
                    state = "unknown";
                    issue(file, "Invalid output name: " + tool);
                }
                targets.append(QJsonObject{{"tool", tool}, {"target", target}, {"status", state}});
                if (state != "active")
                    finding(state == "missing" ? "generator_target_missing" : "generator_target_inactive",
                            tool, target + " (" + state + ')');
            }
        } catch (const std::runtime_error& e) {
            status = "invalid";
            issue(file, QString::fromUtf8(e.what()));
        }
    }
    const auto ini = childPath(roots.value("instance").toString(), "ModOrganizer.ini");
    QJsonValue programs;
    if (const auto config = read(ini)) {
        if (sha256(*config) != saved.value("iniSha256").toString()) invalid("Instance settings changed");
        try {
            const auto options = settingsSection(*config, "customExecutables", false);
            QJsonArray names;
            for (const auto& key : options.order) {
                if (!key.endsWith("\\title")) continue;
                const auto title = options.values.value(key);
                const auto binary = options.values.value(key.chopped(5) + "binary").replace('\\', '/').section('/', -1);
                if (folded(title).contains("bodyslide") || folded(binary).contains("bodyslide")) names.append(title);
            }
            programs = names;
        } catch (const std::runtime_error& e) { issue(ini, QString::fromUtf8(e.what())); }
    }
    return {{"status", status}, {"path", file}, {"targets", targets}, {"bodySlidePrograms", programs}};
}
}
