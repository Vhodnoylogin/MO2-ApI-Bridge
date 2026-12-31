#pragma once
#include "local_input.h"
#include <QHash>
#include <QJsonArray>
#include <QJsonObject>
#include <QSet>

namespace research {
struct InstalledMods {
    DirectoryId root;
    QHash<QString, DirectoryId> directories;
    QJsonArray issues;
    explicit InstalledMods(const LocalFolder& folder);
    QStringList names() const;
    bool operator==(const InstalledMods&) const = default;
};

struct PhysicalFile {
    QString key; // Data/ or Root/ followed by the folded, slash-separated path
    QString relative;
    qint64 size, modified;
    bool operator==(const PhysicalFile&) const = default;
};

struct Layer {
    QString kind, name, path;
    DirectoryId directory;
    QList<PhysicalFile> files;
    QString filePath(const PhysicalFile& file) const;
    QJsonObject provider(const PhysicalFile& file, qsizetype priority) const;
};

struct Projection {
    QString name;
    QList<qsizetype> layers; // highest priority first, indices in PhysicalIndex::sources
    QHash<QString, bool> states;
    QHash<QString, QString> registered;
    bool complete;
    QJsonArray issues, alternatives;
};

// Directory enumeration and metadata only. The inventory is shared by every
// selected profile. No archive member is inferred from a loose file lookup.
class PhysicalIndex {
    QJsonObject saved;
    bool vfs;
    InstalledMods installed;
    QJsonArray scanIssues;
    QHash<QString, qsizetype> mods;
    QSet<QString> redirects;
    qsizetype fileCount = 0;
    QList<PhysicalFile> scan(const Layer& layer, const LocalFolder& root, QJsonArray& issues) const;
    Projection project(const QJsonObject& record) const;
public:
    QList<Layer> sources;
    QList<Projection> profiles;
    explicit PhysicalIndex(const QJsonObject& saved, bool vfs = false);
    qsizetype physicalFiles() const { return fileCount; }
    QJsonObject coverage(const Projection* profile = nullptr) const;
    void recheck() const;
};

QJsonObject projectReport(const QJsonObject& saved, const QJsonObject& request);
}
