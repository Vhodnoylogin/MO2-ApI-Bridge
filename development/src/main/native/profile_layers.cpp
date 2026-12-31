#include "profile_layers.h"
#include "saved_profiles.h"
#include "text.h"
#include <algorithm>
#include <stdexcept>

namespace research {
namespace {
bool excluded(const QString& key) {
    return key.endsWith("_separator") || key.endsWith(".mohidden");
}
QString extended(const QString& path) {
    return path.size() < 248 ? path : QStringLiteral("\\\\?\\") + path;
}
bool contains(const QString& root, const QString& path) {
    return path == root || path.startsWith(root.endsWith('\\') ? root : root + '\\');
}
QJsonObject redirected(const QString& path, const QString& mod = {}) {
    QJsonObject row{{"path", path}, {"reason", "redirected"}};
    if (!mod.isEmpty()) row.insert("mod", mod);
    return row;
}

struct Frame {
    LocalFolder folder;
    QString prefix;
    QList<QString> subdirs;
    bool visited = false;
};
}

QString Layer::filePath(const PhysicalFile& file) const {
    return extended(path + '\\' + QString(file.relative).replace('/', '\\'));
}

QJsonObject Layer::provider(const PhysicalFile& file, qsizetype priority) const {
    return {{"name", name}, {"kind", kind}, {"priority", qint64(priority)},
            {"path", filePath(file)}, {"size", file.size}, {"modifiedNs", file.modified}};
}

InstalledMods::InstalledMods(const LocalFolder& folder) : root(folder.id()) {
    const auto entries = folder.entries();
    if (entries.size() > 20000) throw std::runtime_error("Installed mod inventory exceeds its bound");
    QSet<QString> names;
    for (const auto& entry : entries) {
        const auto key = folded(entry.name);
        if (entry.redirected) {
            if (!excluded(key)) issues.append(redirected(childPath(folder.path(), entry.name), entry.name));
        } else if (entry.directory) {
            if (names.contains(key)) throw std::runtime_error("Ambiguous installed mod directory");
            names.insert(key);
            directories.insert(entry.name, folder.child(entry.name).id());
        }
    }
}

QStringList InstalledMods::names() const {
    QList<std::pair<QString, QString>> sorted;
    for (auto it = directories.cbegin(); it != directories.cend(); ++it) {
        const auto key = folded(it.key());
        if (!excluded(key)) sorted.emplaceBack(key, it.key());
    }
    std::sort(sorted.begin(), sorted.end(), [](const auto& a, const auto& b) {
        return a.first.toUcs4() < b.first.toUcs4();
    });
    QStringList result;
    for (const auto& entry : std::as_const(sorted)) result.append(entry.second);
    return result;
}

QList<PhysicalFile> PhysicalIndex::scan(const Layer& layer, const LocalFolder& root, QJsonArray& issues) const {
    QList<PhysicalFile> files;
    // Use the same LIFO directory order as the reference. Hold one handle
    // per ancestor, regardless of fan-out. Never open a redirected entry.
    QList<Frame> stack{{root, {}, {}}};
    while (!stack.isEmpty()) {
        auto& frame = stack.last();
        if (!frame.visited) {
            frame.visited = true;
            const auto entries = frame.folder.entries();
            for (const auto& item : entries) {
                const auto name = folded(item.name);
                const bool top = frame.prefix.isEmpty();
                if (!vfs && (name.endsWith(".mohidden") ||
                             (top && layer.kind == "mod" && name == "meta.ini"))) continue;
                if (item.redirected) {
                    const auto path = childPath(extended(frame.folder.path()), item.name);
                    issues.append(redirected(path, layer.kind == "mod" ? layer.name : QString{}));
                } else if (item.directory) {
                    if (!vfs || !top || name != "fomod") frame.subdirs.append(item.name);
                } else {
                    if (vfs && top && (name == "readme.txt" || name == "meta.ini")) continue;
                    auto relative = frame.prefix + item.name;
                    auto key = folded(relative);
                    if (!vfs && layer.kind != "data" && key.startsWith("root/")) key[0] = 'R';
                    else key.prepend(QStringLiteral("Data/"));
                    // Reject unrepresentable dates rather than silently wrapping a 64-bit nanosecond value.
                    constexpr qint64 epoch = 116444736000000000LL;
                    if (item.modified < epoch + INT64_MIN / 100 || item.modified > epoch + INT64_MAX / 100)
                        throw std::runtime_error("File time outside supported range");
                    files.append({std::move(key), std::move(relative), item.size, (item.modified - epoch) * 100});
                }
            }
        }
        if (frame.subdirs.isEmpty()) {
            stack.removeLast();
        } else {
            const auto child = frame.subdirs.takeLast();
            stack.append(Frame{frame.folder.child(child), frame.prefix + child + '/', {}});
        }
    }
    std::sort(files.begin(), files.end(), [](const auto& a, const auto& b) { return a.key < b.key; });
    for (qsizetype i = 1; i < files.size(); ++i) {
        if (files[i - 1].key == files[i].key)
            throw std::runtime_error(("Ambiguous path within one layer: " + root.path() + '/' +
                                      files[i].relative).toStdString());
    }
    return files;
}

PhysicalIndex::PhysicalIndex(const QJsonObject& report, bool nativeView)
    : saved(report), vfs(nativeView),
      installed(LocalFolder(saved.value("paths").toObject().value("mods").toString())) {
    if (saved.value("schema") != "mo2-bridge/saved/1" || saved.value("source") != "saved")
        throw std::runtime_error("Expected a Bridge saved export");
    const auto paths = saved.value("paths").toObject();
    if (!paths.contains("game")) throw std::runtime_error("A physical gamePath is required for projection");
    const LocalFolder root(paths.value("mods").toString());
    const LocalFolder overwrite(paths.value("overwrite").toString());
    const auto data = LocalFolder(paths.value("game").toString()).child("Data");
    const QList<LocalFolder> folders{root, overwrite, data};
    for (qsizetype i = 1; i < folders.size(); ++i) {
        for (qsizetype j = 0; j < i; ++j) {
            const auto a = folded(folders[i].path()), b = folded(folders[j].path());
            if (contains(a, b) || contains(b, a) || folders[i].id() == folders[j].id())
                throw std::runtime_error("Overlapping physical layers");
        }
    }
    if (installed.root != root.id()) throw std::runtime_error("Installed directories changed");
    scanIssues = installed.issues;
    for (const auto& issue : std::as_const(scanIssues))
        redirects.insert(folded(issue.toObject().value("mod").toString()));
    auto add = [&](const QString& kind, const QString& name, const LocalFolder& folder) {
        auto& layer = sources.emplaceBack(Layer{kind, name, folder.path(), folder.id(), {}});
        layer.files = scan(layer, folder, scanIssues);
        fileCount += layer.files.size();
    };
    add("overwrite", "Overwrite", overwrite);
    for (const auto& name : installed.names()) {
        const auto folder = root.child(name);
        if (folder.id() != installed.directories.value(name)) throw std::runtime_error("Installed directory replaced");
        mods.insert(folded(name), sources.size());
        add("mod", name, folder);
    }
    add("data", "Data", data);
    const auto records = saved.value("profiles").toArray();
    for (const auto& record : records) profiles.append(project(record.toObject()));
}

Projection PhysicalIndex::project(const QJsonObject& record) const {
    Projection result;
    result.name = record.value("profile").toString();
    result.complete = record.value("complete").toBool();
    const auto docs = record.value("documents").toObject();
    for (const auto name : {"modlist.txt", "plugins.txt", "loadorder.txt"}) {
        const auto status = docs.value(name).toObject().value("status");
        if (status != "present")
            result.issues.append(QJsonObject{{"profile", result.name}, {"document", name}, {"reason", status}});
    }
    result.layers.append(0);
    const auto rows = docs.value("modlist.txt").toObject().value("rows").toArray();
    for (const auto& row : rows) {
        const auto fields = row.toObject();
        const auto marker = fields.value("marker").toString(), name = fields.value("name").toString();
        const auto key = folded(name);
        if (vfs && marker == "*" && (name.startsWith("DLC: ") || name.startsWith("Creation Club: "))) {
            const auto stem = key.mid(key.indexOf(": ") + 2);
            for (const auto suffix : {".esm", ".esl", ".esp", ".bsa"}) result.registered.insert(stem + suffix, name);
        }
        if ((marker != "+" && marker != "-") || key.endsWith("_separator")) continue;
        const bool active = marker == "+";
        result.states.insert(key, active);
        const auto it = mods.constFind(key);
        if (it == mods.cend()) {
            if (!redirects.contains(key))
                (active ? result.issues : result.alternatives).append(QJsonObject{
                    {"profile", result.name}, {"mod", name}, {"reason", "missing-mod"}});
        } else if (active) result.layers.append(*it);
    }
    result.layers.append(sources.size() - 1);
    return result;
}

QJsonObject PhysicalIndex::coverage(const Projection* profile) const {
    const bool complete = profile ? profile->complete : saved.value("complete").toBool();
    QJsonArray issues, alternatives;
    for (const auto& item : profiles) {
        if (profile && item.name != profile->name) continue;
        for (const auto& issue : item.issues) issues.append(issue);
        for (const auto& issue : item.alternatives) alternatives.append(issue);
    }
    for (const auto& row : scanIssues) {
        const auto issue = row.toObject();
        qsizetype disabled = 0;
        if (issue.value("reason") == "redirected" && issue.contains("mod")) {
            const auto key = folded(issue.value("mod").toString());
            for (const auto& item : profiles)
                if ((!profile || item.name == profile->name) && !item.states.value(key, true)) ++disabled;
        }
        if (disabled) alternatives.append(issue);
        if (disabled < (profile ? 1 : profiles.size())) issues.append(issue);
    }
    return {{"complete", complete && issues.isEmpty()}, {"issues", issues},
            {"alternativesComplete", alternatives.isEmpty()}, {"alternativeIssues", alternatives}};
}

void PhysicalIndex::recheck() const {
    auto issues = installed.issues;
    const LocalFolder root(saved.value("paths").toObject().value("mods").toString());
    if (InstalledMods(root) != installed) throw std::runtime_error("Installed directories changed");
    for (const auto& source : sources) {
        const auto folder = source.kind == "mod" ? root.child(source.name) : LocalFolder(source.path);
        if (folder.id() != source.directory || scan(source, folder, issues) != source.files)
            throw std::runtime_error(("Physical layer changed: " + source.path).toStdString());
    }
    if (issues != scanIssues) throw std::runtime_error("Physical scan errors changed");
    recheckSaved(saved);
}
}
