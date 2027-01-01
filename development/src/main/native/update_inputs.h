#pragma once
#include "catalog.h"
#include "update_policy.h"
#include <QMap>

namespace MOBase { class IOrganizer; }

namespace bridge::updates {
using Page = QPair<QString,int>;

struct PageInputs {
    Downloads downloaded;
    QMap<QString,qint64> byName;
    QStringList installations;
    qint64 installed = 0, disk = 0;
};

struct Target {
    QJsonObject card;
    Page page;
};

// Value snapshot. No MO2 calls after capture().
struct Snapshot {
    QString root, managed;
    QHash<QString,QString> aliases;
    QList<Target> targets;
    QMap<Page,PageInputs> pages;
    QHash<QString,qint64> times;
    int offset = 0, limit = 50, total = 0, timeoutMs = 30000;
    bool all = false;
    int issues = 0;

    void index();
    QJsonObject verdict(const Target& target, const QJsonArray& files, const Catalog& messages, int count) const;
};
Snapshot capture(MOBase::IOrganizer& host, const QJsonObject& args, const QJsonObject& config, const Catalog& messages);
}
