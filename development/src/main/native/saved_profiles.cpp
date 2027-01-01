#include "saved_profiles.h"
#include "local_input.h"
#include "saved_document.h"
#include "saved_layout.h"
#include "saved_plugins.h"
#include "text.h"
#include "reader_version.h"
#include <algorithm>
#include <array>
#include <QSet>
#include <stdexcept>

namespace research {
namespace {
constexpr auto orderFiles = std::array{"modlist.txt", "plugins.txt", "loadorder.txt"};

QStringList profileNames(const QString& root, const QStringList& requested) {
    QSet<QString> seen;
    QList<std::pair<QString, QString>> names;
    for (const auto& item : children(root)) {
        if (!item.directory) continue;
        auto key = folded(item.name);
        if (seen.contains(key)) throw std::runtime_error("Missing or ambiguous profile directories");
        seen.insert(key);
        if (!requested.isEmpty() && !requested.contains(item.name)) continue;
        if (item.redirected) throw std::runtime_error("MO2 profile directory is linked or redirected");
        names.emplaceBack(std::move(key), item.name);
    }
    if (seen.isEmpty()) throw std::runtime_error("Missing or ambiguous profile directories");
    if (!requested.isEmpty() && requested.size() != names.size())
        throw std::runtime_error(("Unknown profile: " + requested.join(", ")).toStdString());
    std::sort(names.begin(), names.end(), [](const auto& a, const auto& b) {
        return a.first.toUcs4() < b.first.toUcs4();
    });
    QStringList ordered;
    for (const auto& item : names) ordered.append(item.second);
    return ordered;
}

QJsonObject readProfile(const QString& root, const QString& name, const QString& game) {
    const auto folder = childPath(root, name);
    QJsonObject documents;
    bool complete = true;
    for (const auto file : orderFiles) {
        const auto path = childPath(folder, file);
        auto doc = savedDocument(file, readOptional(path));
        complete = complete && doc.value("status") == "present";
        doc.insert("path", path);
        documents.insert(file, doc);
    }
    const auto plugins = savedPlugins(documents, game);
    QJsonObject counts;
    for (const auto& entry : plugins) {
        const auto state = entry.toObject().value("state").toString();
        counts.insert(state, counts.value(state).toInt() + 1);
    }
    return {{"profile", name}, {"documents", documents}, {"plugins", plugins},
            {"pluginCounts", counts}, {"complete", complete}};
}
}

void recheckSaved(const QJsonObject& saved) {
    const auto paths = saved.value("paths").toObject();
    const auto root = paths.value("profiles").toString();
    const auto records = saved.value("profiles").toArray();
    QStringList filter;
    for (const auto& v : saved.value("profileFilter").toArray()) filter.append(v.toString());
    const auto names = profileNames(root, filter);
    if (records.size() != names.size()) throw std::runtime_error("Profile list changed during export");
    for (qsizetype i = 0; i < names.size(); ++i) {
        const auto record = records[i].toObject();
        if (record.value("profile") != names[i])
            throw std::runtime_error("Profile list changed during export");
        const auto folder = childPath(root, names[i]);
        const auto docs = record.value("documents").toObject();
        for (const auto file : orderFiles) {
            const auto raw = readOptional(childPath(folder, file));
            const auto digest = docs.value(file).toObject().value("sha256");
            if (raw ? sha256(*raw) != digest.toString() : !digest.isUndefined())
                throw std::runtime_error(("MO2 profile order differs from preflight: " + QString(file)).toStdString());
        }
    }
    const auto info = savedLayout(paths.value("instance").toString());
    for (auto it = info.begin(); it != info.end(); ++it)
        if (it.value() != saved.value(it.key()))
            throw std::runtime_error("MO2 configuration or profile list changed during export");
    if (names != profileNames(root, filter))
        throw std::runtime_error("Profile list changed during export");
}

QJsonObject exportSaved(const QString& instance, const QJsonObject& expectedRoots, const QString& profile) {
    auto report = savedLayout(instance);
    const auto paths = report.value("paths").toObject();
    verifyRoots(paths, expectedRoots);
    const auto root = paths.value("profiles").toString();
    const auto game = report.value("game").toString();
    const auto names = profileNames(root, profile.isEmpty() ? QStringList{} : QStringList{profile});
    QJsonArray records;
    bool complete = true;
    for (const auto& name : names) {
        auto record = readProfile(root, name, game);
        complete = complete && record.value("complete").toBool();
        records.append(record);
    }
    report.insert("schema", "mo2-bridge/saved/1");
    report.insert("source", "saved");
    report.insert("atomic", false);
    report.insert("autotestVersion", readerVersion);
    report.insert("profiles", records);
    report.insert("complete", complete);
    if (!profile.isEmpty()) report.insert("profileFilter", QJsonArray{profile});
    recheckSaved(report);
    return report;
}
}
