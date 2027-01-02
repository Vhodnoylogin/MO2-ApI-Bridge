#pragma once
#include "local_input.h"
#include "text.h"
#include <QHash>
#include <QJsonArray>
#include <QJsonObject>
#include <QSet>

namespace research {
// A manager supplies the actual visible files or an ordered projection.
// Paths are relative to each source. No manager directories are discovered here.
QString extended(const QString& path);
qint64 unixNanoseconds(qint64 ticks);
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
    QList<qsizetype> layers; // highest priority first, indices in Inventory::sources
    QHash<QString, bool> states;
    QHash<QString, QString> registered;
    bool complete;
    QJsonArray issues, alternatives;
};

struct Inventory {
    QList<Layer> sources;
};

bool pluginFile(const QString& key);
QString booleanText(bool value);
QString listText(const QStringList& list);
QString physicalPath(const QString& indexedPath);
void increment(QJsonObject& counts, const QString& name, qint64 amount = 1);

struct Provider {
    qsizetype layer;
    const PhysicalFile* file;
};

// JSON objects are unordered in Qt. Preserve the reference's first-encounter
// order separately wherever it determines array positions or fingerprints.
struct ProviderMap {
    QStringList keys;
    QHash<QString, QList<Provider>> chains;
    void add(const QString& key, Provider ref);
    const Provider* first(const QString& key) const;
};

}
