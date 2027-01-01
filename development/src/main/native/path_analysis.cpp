#include "path_analysis.h"
#include "mod_observation.h"
#include "local_input.h"
#include <QDir>
#include <QThread>
#include <QtConcurrent/QtConcurrentRun>
#include <stdexcept>
#include <windows.h>

namespace bridge::inventory {
namespace {
QJsonValue loose(const research::LocalFolder& root, research::LocalFolder& parent, const QString& path) {
    const auto separator = path.lastIndexOf('/');
    if (separator < 0) parent = root;
    else {
        // Keep only the last verified directory chain. A missing, locked or
        // redirected parent must never become a cached negative result.
        const auto directory = root.path() + '\\' + QDir::toNativeSeparators(path.left(separator));
        const auto next = parent.nearby(directory);
        if (!next.exists()) return false;
        parent = next;
    }
    const auto file = "\\\\?\\" + research::childPath(parent.path(), path.mid(separator + 1));
    const auto attributes = GetFileAttributesW(reinterpret_cast<LPCWSTR>(file.utf16()));
    if (attributes == INVALID_FILE_ATTRIBUTES)
        return GetLastError() == ERROR_FILE_NOT_FOUND ? QJsonValue(false) : QJsonValue(QJsonValue::Null);
    if (attributes & FILE_ATTRIBUTE_REPARSE_POINT) return QJsonValue::Null;
    return !(attributes & (FILE_ATTRIBUTE_DEVICE | FILE_ATTRIBUTE_DIRECTORY));
}

QJsonObject looseFiles(const QString& directory, const QStringList& paths) {
    QJsonObject files;
    try {
        const research::LocalFolder root(QDir::toNativeSeparators(directory));
        if (!root.exists()) return {};
        auto parent = root;
        for (const auto& path : paths) {
            if (files.contains(path)) continue;
            try { files.insert(path, loose(root, parent, path)); }
            catch (const std::exception&) { files.insert(path, QJsonValue::Null); }
        }
    } catch (const std::exception&) {}
    return files;
}
}

QFuture<QJsonObject> analyzeBatch(QObject& owner, QThreadPool& pool, const QString& mod,
                                  const QStringList& paths, const CapturePaths& capture) {
    if (QThread::currentThread() != owner.thread())
        throw std::logic_error("Path observation requires the organizer thread");
    const auto before = capture(true);
    const auto root = before.state.value("target").toObject().value("path").toString();
    return QtConcurrent::run(&pool, [root, paths] { return looseFiles(root, paths); })
        .then(&owner, [mod, paths, before, capture](const QJsonObject& files) {
            std::optional<PathSample> after;
            try { after = capture(false); }
            catch (const std::exception&) {} // No second sample means no usable batch.
            return pathReport(mod, paths, before, after, files);
        });
}

QJsonObject pathReport(const QString& mod, const QStringList& paths, const PathSample& before,
                       const std::optional<PathSample>& after, const QJsonObject& files) {
    const bool moved = after && before.providers != after->providers;
    const bool unchanged = after && !moved && before.state == after->state;
    auto snapshot = evidence({{"before", before.state}, {"after", after ? QJsonValue(after->state) : QJsonValue::Null}});
    snapshot.insert("mappingRechecked", after.has_value());
    if (!after) snapshot.insert("reason", "native-sampling-failed");
    else if (!unchanged) {
        snapshot.insert("state", "diverged");
        if (moved) snapshot.insert("reason", "native-mapping-changed");
    }
    QJsonArray rows;
    bool complete = unchanged;
    for (const auto& path : paths) {
        const auto value = before.providers.value(path);
        const auto origins = unchanged && value.isArray() ? value : QJsonValue(QJsonValue::Null);
        const auto member = unchanged && files.value(path).isBool() ? files.value(path) : QJsonValue(QJsonValue::Null);
        const bool known = origins.isArray() && member.isBool();
        complete &= known;
        const auto names = origins.toArray();
        rows.append(QJsonObject{{"path", path}, {"looseMember", member}, {"origins", origins},
            {"status", !after ? "native-unavailable" : !unchanged ? "snapshot-diverged" : known ? "ok" : "unknown"},
            {"provider", origins.isArray() ? QJsonValue(names.contains(mod)) : QJsonValue(QJsonValue::Null)},
            {"winner", names.isEmpty() ? QJsonValue(QJsonValue::Null) : names.first()}});
    }
    return {{"mod", mod}, {"snapshot", snapshot}, {"complete", complete},
            {"count", paths.size()}, {"files", rows}};
}
}
