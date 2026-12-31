#pragma once
#include <imoinfo.h>
#include <QJsonDocument>
#include <QJsonObject>
#include <QSaveFile>

namespace live {
inline QString canonical(const QString& path) {
    return QFileInfo(path).canonicalFilePath();
}

inline bool fixture(MOBase::IOrganizer& host, const QString& root) {
    return !root.isEmpty() && QFileInfo(root).fileName().startsWith("native-test-") &&
        host.profileName() == "Bridge Native" && canonical(host.basePath()) == root &&
        canonical(host.profilePath()) == root + "/profiles/Bridge Native" &&
        canonical(host.downloadsPath()) == root + "/downloads" &&
        canonical(host.modsPath()) == root + "/mods" &&
        canonical(host.overwritePath()) == root + "/overwrite";
}

inline bool save(const QString& path, const QJsonObject& result) {
    QSaveFile out(path);
    const auto data = QJsonDocument(result).toJson(QJsonDocument::Compact);
    return out.open(QIODevice::WriteOnly) && out.write(data) == data.size() && out.commit();
}

}
