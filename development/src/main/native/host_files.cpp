#include "host_files.h"
#include "plugin_graph.h"
#include "text.h"
#include <QDir>
#include <QSettings>
#include <algorithm>
#include <windows.h>

namespace bridge::disk {
using namespace research;

namespace {
[[noreturn]] void bad(const QString& reason) { throw std::invalid_argument(reason.toStdString()); }

QString childName(const QString& prefix, const QString& name) {
    return prefix.isEmpty() ? name : prefix + "/" + name;
}

class ReadSettings {
    HANDLE handle = INVALID_HANDLE_VALUE;
public:
    explicit ReadSettings(const QString& file) {
        const auto name = "\\\\?\\" + QDir::toNativeSeparators(file);
        handle = CreateFileW(reinterpret_cast<LPCWSTR>(name.utf16()), GENERIC_READ, FILE_SHARE_READ,
                             nullptr, OPEN_EXISTING, FILE_FLAG_OPEN_REPARSE_POINT, nullptr);
        if (handle == INVALID_HANDLE_VALUE) {
            if (GetLastError() == ERROR_FILE_NOT_FOUND) return;
            bad("Unreadable profile settings");
        }
        BY_HANDLE_FILE_INFORMATION info{};
        if (!GetFileInformationByHandle(handle, &info) || info.nNumberOfLinks != 1 ||
            (info.dwFileAttributes & (FILE_ATTRIBUTE_REPARSE_POINT | FILE_ATTRIBUTE_DIRECTORY))) {
            CloseHandle(handle);
            bad("Unsafe profile settings path");
        }
    }
    ~ReadSettings() { if (handle != INVALID_HANDLE_VALUE) CloseHandle(handle); }
    Q_DISABLE_COPY_MOVE(ReadSettings)
    bool missing() const { return handle == INVALID_HANDLE_VALUE; }
};

struct Visit { LocalFolder folder; QString prefix; };

int integer(const QJsonObject& object, const char* key, int fallback) {
    if (!object.contains(key)) return fallback;
    bool accepted = false;
    const auto number = object.value(key).toString().toInt(&accepted);
    if (!accepted) bad("Expected offset >= 0 and limit >= 1");
    return number;
}
}

QJsonValue settingBool(const QVariant& value) {
    const auto kind = value.typeId();
    if (kind == QMetaType::Bool) return value.toBool();
    if (kind == QMetaType::QString || kind == QMetaType::Int || kind == QMetaType::LongLong ||
        kind == QMetaType::UInt || kind == QMetaType::ULongLong) {
        const auto s = value.toString().toLower();
        if (s == "true" || s == "1") return true;
        if (s == "false" || s == "0") return false;
    }
    return QJsonValue::Null;
}

QString member(QString path, const Catalog& messages) {
    path.replace('\\', '/');
    if (path.isEmpty() || !validMember(path)) bad(messages("err.installFiles"));
    return path;
}

QStringList profileNames(const QString& root) {
    QStringList names;
    for (const auto& entry : children(localPath(root))) if (entry.directory) names.append(entry.name);
    std::sort(names.begin(), names.end(), unicodeLess);
    return names;
}

QString profileName(const QString& requested, const Catalog& messages) {
    if (!validPart(requested) || requested != requested.trimmed())
        bad(messages("err.profileName", {{"name", requested}}));
    return requested;
}

QString selectedProfile(const QString& root, const QString& requested, const Catalog& messages) {
    const auto key = folded(profileName(requested, messages));
    QStringList matches;
    for (const auto& name : profileNames(root)) if (folded(name) == key) matches.append(name);
    if (matches.size() != 1) bad(messages("err.noSuchProfile", {{"profile", requested}}));
    const auto name = matches.first();
    try {
        if (LocalFolder(localPath(root)).child(name).exists()) return name;
    } catch (const std::exception&) {}
    bad(messages("err.profilePath", {{"profile", name}}));
}

void checkProfileFile(const QString& file) {
    const LocalFolder parent(localPath(QFileInfo(file).absolutePath()));
    if (!parent.exists() || ReadSettings(file).missing()) bad("Missing profile settings");
}

QJsonObject profileFlags(const QString& root, const QString& name) {
    const auto dir = LocalFolder(localPath(root)).child(name);
    if (!dir.exists()) bad("Profile directory unavailable");
    const auto path = childPath(dir.path(), "settings.ini");
    const ReadSettings hold(path);
    QJsonObject flags{{"localSaves", QJsonValue::Null}, {"localSettings", QJsonValue::Null}};
    if (hold.missing()) return flags;
    QSettings values(path, QSettings::IniFormat);
    values.setFallbacksEnabled(false);
    flags.insert("localSaves", settingBool(values.value("LocalSaves")));
    flags.insert("localSettings", settingBool(values.value("LocalSettings")));
    if (values.status() != QSettings::NoError) bad("Unreadable profile settings");
    return flags;
}

QJsonObject overwrite(const QString& root) {
    if (!QDir::isAbsolutePath(root)) bad("Overwrite directory unavailable");
    QList<Visit> stack;
    QStringList skipped;
    QList<QPair<QString, DirectoryEntry>> files;
    try { stack.append({LocalFolder(localPath(root)), {}}); }
    catch (const std::exception&) { skipped.append("."); }
    int count = 0;
    while (!stack.isEmpty()) {
        const auto current = stack.takeLast();
        QList<DirectoryEntry> entries;
        try { entries = current.folder.entries(); }
        catch (const std::exception&) {
            skipped.append(current.prefix.isEmpty() ? "." : current.prefix);
            continue;
        }
        for (const auto& file : std::as_const(entries)) {
            if (++count > 10000) bad("Overwrite inventory too large");
            const auto path = childName(current.prefix, file.name);
            if (file.redirected) skipped.append(path);
            else if (file.directory) {
                try { stack.append({current.folder.child(file.name), path}); }
                catch (const std::exception&) { skipped.append(path); }
            } else files.append({path, file});
        }
    }
    std::sort(skipped.begin(), skipped.end(), unicodeLess);
    std::sort(files.begin(), files.end(), [](const auto& a, const auto& b) { return unicodeLess(a.first, b.first); });
    QJsonArray rows;
    for (const auto& [path, file] : std::as_const(files)) {
        const auto delta = file.modified - 116444736000000000LL;
        if (delta < INT64_MIN / 100 || delta > INT64_MAX / 100) bad("Unsupported Overwrite file time");
        rows.append(QJsonObject{{"path", path}, {"bytes", file.size}, {"modifiedNs", delta * 100}});
    }
    return {{"files", rows}, {"skipped", QJsonArray::fromStringList(skipped)},
            {"complete", skipped.isEmpty()}, {"atomic", false}};
}

void Inventory::error(QString phase, QString path, QString reason, int limit) {
    ++failures;
    if (errors.size() < limit) errors.append(QJsonObject{{"phase", phase}, {"path", path}, {"error", reason}});
}

QJsonObject Inventory::diagnostics() const { return {{"errorCount", failures}, {"errors", errors}}; }

QStringList Inventory::first(qsizetype count) const {
    auto result = files;
    count = qBound<qsizetype>(0, count, result.size());
    if (count < result.size()) {
        std::partial_sort(result.begin(), result.begin() + count, result.end(), unicodeLess);
        result.resize(count);
    } else std::sort(result.begin(), result.end(), unicodeLess);
    return result;
}

Inventory inventory(const QString& root, const QString& path, int limit) {
    Inventory result;
    QString current = root;
    try {
        auto dir = LocalFolder(localPath(root));
        if (!dir.exists()) bad("Mod directory unavailable");
        if (!path.isEmpty()) {
            for (const auto& part : path.split('/')) {
                current = childPath(current, part);
                dir = dir.child(part);
                if (!dir.exists()) bad("Invalid or redirected mod subdirectory");
            }
        }
        QList<Visit> stack{{dir, path}};
        while (!stack.isEmpty()) {
            const auto item = stack.takeLast();
            QList<DirectoryEntry> entries;
            try { entries = item.folder.entries(); }
            catch (const std::exception& e) {
                result.error("inventory", item.folder.path(), QString::fromUtf8(e.what()), limit);
                continue;
            }
            for (const auto& file : std::as_const(entries)) {
                const auto rel = childName(item.prefix, file.name);
                if (file.redirected) {
                    result.error("inventory", rel, "Redirected mod entry", limit);
                    continue;
                }
                if (file.directory) {
                    try { stack.append({item.folder.child(file.name), rel}); }
                    catch (const std::exception& e) { result.error("inventory", rel, QString::fromUtf8(e.what()), limit); }
                } else if (!item.prefix.isEmpty() || file.name.compare("meta.ini", Qt::CaseInsensitive) != 0)
                    result.files.append(rel);
            }
        }
    } catch (const std::exception& e) { result.error("inventory", current, QString::fromUtf8(e.what()), limit); }
    return result;
}

QJsonObject page(const QString& root, const QString& profile, const QString& name, const QString& folder,
                 const QJsonObject& query, int errorLimit) {
    const auto offset = integer(query, "offset", 0), limit = integer(query, "limit", errorLimit);
    if (offset < 0 || limit < 1) bad("Expected offset >= 0 and limit >= 1");
    const auto all = inventory(root, folder, errorLimit);
    const auto selected = all.first(qsizetype(offset) + limit).mid(offset);
    return {{"mod", name}, {"profile", profile}, {"offset", offset}, {"total", all.files.size()},
            {"files", QJsonArray::fromStringList(selected)}, {"more", offset + selected.size() < all.files.size()},
            {"atomic", false}, {"complete", !all.failures}, {"errorCount", all.failures}, {"errors", all.errors}};
}
}
