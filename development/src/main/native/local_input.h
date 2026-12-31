#pragma once
#include <QByteArray>
#include <QStringList>
#include <optional>

namespace research {
struct DirectoryEntry {
    QString name;
    bool redirected, directory;
    qint64 size, modified; // bytes and Windows FILETIME ticks
};

// All exported paths use their native spelling. The extended prefix is
// strictly internal to the Win32 calls, never accepted from a caller.
QString localPath(QString raw, const QString& base = {});
QString childPath(const QString& directory, const QString& filename);
QList<DirectoryEntry> children(const QString& directory);
std::optional<QByteArray> readOptional(const QString& path, int limit = 4 * 1024 * 1024);
QByteArray readRequired(const QString& path, int limit = 4 * 1024 * 1024);
}
