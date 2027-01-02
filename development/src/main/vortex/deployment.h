#pragma once
#include "review.h"
#include <QMap>
#include <QSet>

namespace vortex {
using namespace research;

QString required(const QJsonObject& row, const QString& key);
bool flag(const QJsonObject& row, const QString& key);
QJsonArray array(const QJsonObject& row, const QString& key);
QString relative(QString name);
void check(bool ok, const QString& reason);

struct Mod {
    QString id, source, type, name;
    bool enabled;
    QSet<QString> overrides;
};

// Only explicit, resolved before/after constraints. An unresolved or partial
// order cannot be turned into a file priority by sorting mod names.
class Rules {
    QHash<QString, QSet<QString>> successors;
    QHash<QString, QSet<QString>> reachable;
    QSet<QString> unresolved, cycleCandidates;
    const QSet<QString>& after(const QString& id);
public:
    QMap<QString,Mod> mods;
    QHash<QString,QString> byFolder;
    explicit Rules(const QJsonArray& items);
    QJsonObject prediction(const QStringList& active);
};

QJsonObject inspect(const QJsonObject& input);
}
