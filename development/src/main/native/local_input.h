#pragma once
#include <QByteArray>
#include <QMap>
#include <QDeadlineTimer>
#include <QStringList>
#include <memory>
#include <optional>

namespace research {
struct DirectoryEntry {
    QString name;
    bool redirected, directory;
    qint64 size, modified; // bytes and Windows FILETIME ticks
};

struct DirectoryId {
    quint32 volume;
    quint64 file;
    bool operator==(const DirectoryId&) const = default;
};

struct FileStamp {
    DirectoryId id;
    qint64 size, modified, created;
    bool regular;
    bool operator==(const FileStamp&) const = default;
};

// Each child holds its ancestors against replacement until the scan returns.
// Do not reopen the entire path for every subdirectory of a large mod.
class LocalFolder {
    struct Node;
    std::shared_ptr<const Node> current;
    QString directory;
    LocalFolder(const LocalFolder& parent, const QString& name);
    void descend(const QString& name);
public:
    explicit LocalFolder(const QString& path);
    LocalFolder child(const QString& name) const;
    const QString& path() const { return directory; }
    bool exists() const { return current != nullptr; }
    DirectoryId id() const;
    QList<DirectoryEntry> entries() const;
    FileStamp stamp(const QString& name) const;
};

// Never accept an extended prefix from a caller. Long absolute provider
// paths can be emitted with that prefix for consumers of the JSON report.
QString localPath(QString raw, const QString& base = {});
QString childPath(const QString& directory, const QString& filename);
bool validPart(QStringView name);
QList<DirectoryEntry> children(const QString& directory);
std::optional<QByteArray> readOptional(const QString& path, int limit = 4 * 1024 * 1024);
QByteArray readRequired(const QString& path, int limit = 4 * 1024 * 1024);
QString verifiedDigest(const QString& path, const FileStamp& expected, const QDeadlineTimer& deadline);

// Retain a digest, including an explicit absent value, for each input.
// Archive payloads are hashed incrementally and are never extracted.
class PinnedInputs {
    struct Pin { QString digest; qint64 limit; };
    QMap<QString, Pin> pins;
    void remember(const QString& path, const QString& digest, qint64 limit);
public:
    std::optional<QByteArray> read(const QString& path, int limit);
    QString digest(const QString& path, qint64 limit, quint32* crc = nullptr);
    void recheck() const;
};
}
