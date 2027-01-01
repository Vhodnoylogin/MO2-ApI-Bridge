#pragma once
#include "catalog.h"
#include "local_input.h"
#include <QJsonArray>
#include <QJsonObject>
#include <QVariant>

namespace bridge::disk {
class ReadLock {
    research::LocalFolder parent;
    void* handle;
public:
    enum class Names { Unique, SharedReadOnlyArchive };
    explicit ReadLock(const QString& file, Names names = Names::Unique);
    ReadLock(const research::LocalFolder& directory, const QString& leaf, Names names = Names::Unique);
    ~ReadLock();
    Q_DISABLE_COPY_MOVE(ReadLock)
    bool missing() const;
};
QJsonValue settingBool(const QVariant& value);
QString member(QString path, const Catalog& messages);
QStringList profileNames(const QString& root);
QString profileName(const QString& requested, const Catalog& messages);
QString selectedProfile(const QString& root, const QString& requested, const Catalog& messages);
QJsonObject profileFlags(const QString& root, const QString& name);
void checkProfileFile(const QString& path);
QJsonObject overwrite(const QString& root);
struct Inventory {
    QStringList files;
    int failures = 0;
    QJsonArray errors;
    void error(QString phase, QString path, QString reason, int limit);
    QJsonObject diagnostics() const;
    QStringList first(qsizetype count) const;
};
Inventory inventory(const QString& root, const QString& path, int limit, bool includeMetadata = false);
QJsonObject page(const QString& root, const QString& profile, const QString& name, const QString& folder,
                 const QJsonObject& query, int errorLimit);
}
