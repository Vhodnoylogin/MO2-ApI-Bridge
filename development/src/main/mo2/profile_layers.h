#pragma once
#include "inventory.h"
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

// Directory enumeration and metadata only. The inventory is shared by every
// selected profile. No archive member is inferred from a loose file lookup.
class PhysicalIndex : public Inventory {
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
    QList<Projection> profiles;
    explicit PhysicalIndex(const QJsonObject& saved, bool vfs = false);
    qsizetype physicalFiles() const { return fileCount; }
    QJsonObject coverage(const Projection* profile = nullptr) const;
    void recheck() const;
};

QJsonObject projectReport(const QJsonObject& saved, const QJsonObject& request);
}
