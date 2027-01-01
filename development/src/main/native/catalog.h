#pragma once
#include <QMap>
#include <QString>

namespace bridge {
// Load one immutable set of localized strings before starting the listener.
// No disk reads or cross-thread calls to the UI are required to report errors.
class Catalog {
    QMap<QString, QString> texts;
public:
    Catalog() = default;
    explicit Catalog(const QString& localeDirectory, const QString& language = "en");
    QString operator()(const QString& key, const QMap<QString, QString>& args = {}) const;
};
}
