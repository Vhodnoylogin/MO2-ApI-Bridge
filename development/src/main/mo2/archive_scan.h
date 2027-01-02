#pragma once
#include "fomod.h"
#include "archives/archive_reader.h"
#include "host_files.h"
#include <QMutex>

namespace bridge::install {
struct Index {
    fomod::Members members;
    QMap<QString,qint64> sizes;
    QStringList configs;
};
Index listing(const archives::Inventory& entries);
QString localArchive(QString path, const Catalog& messages);

struct Archive {
    QString path, digest;
    research::FileStamp stamp{};
    std::shared_ptr<disk::ReadLock> pin;
    fomod::Members members;
    QList<fomod::Document> configs;
    QJsonObject evidence;
    qsizetype extracted = 0; // Diagnostic only. Never authorizes a decision.
    void verify() const;
};

// A cache belongs to one Bridge session. It never contains a decision,
// installed files, an extracted tree or an open handle to the user's archive.
class ArchiveCache {
    struct Entry;
    std::shared_ptr<Entry> last;
    QMutex mutex;
    QJsonObject settings;
    Catalog messages;
public:
    ArchiveCache(QJsonObject config, Catalog catalog) : settings(std::move(config)), messages(std::move(catalog)) {}
    // With no mappings this reads the static FOMOD documents. Otherwise
    // it verifies the supplied source paths and returns the payload manifest.
    Archive inspect(const QJsonObject& body, bool discover, const QJsonArray& mappings = {});
};
}
