#pragma once
#include <QString>
#include <QVariant>
#include <QList>
#include <functional>

namespace bridge::programs {
// MO2 stores the executable list globally and its output and DLL bindings
// per profile. Do not silently orphan either group during a rename.
bool flushProfile(const QString& path);
class Migration {
    using Values = QMap<QString, QVariant>;
    struct Entry { QString path; Values before; };
    QList<Entry> changes;
    QString from, to;
public:
    Migration(const QString& profiles, const QString& title, const QString& replacement);
    bool commit(const std::function<bool()>& apply) const;
};
}
