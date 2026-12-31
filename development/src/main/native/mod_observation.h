#pragma once
#include "catalog.h"
#include <QJsonObject>
#include <QJsonArray>
#include <QVariant>

namespace MOBase { class IOrganizer; class IModInterface; }

namespace bridge::inventory {
QString orderDigest(const QJsonArray& rows);
QJsonObject target(MOBase::IOrganizer& host, const QString& name, const MOBase::IModInterface* mod);
QJsonObject identity(MOBase::IOrganizer& host, const QString& instance, const QString& boot, const QString& name,
                     bool order, bool exact, const Catalog& messages);
QJsonObject evidence(const QJsonObject& observations);
QString nexusDomain(MOBase::IOrganizer& host, const QString& game, const QJsonObject& config);
QString modName(const QJsonObject& args, const Catalog& messages);
QJsonObject basicCard(MOBase::IOrganizer& host, const QString& name, const MOBase::IModInterface* mod,
                      const QJsonObject& target, const QJsonObject& config);
struct Card {
    QJsonObject fields, target;
    QVariant provenance;
    bool available;
    QJsonObject read(int limit) const;
};
Card card(MOBase::IOrganizer& host, const QString& instance, const QString& boot, const QString& name,
          bool order, const Catalog& messages, const QJsonObject& config);
QJsonObject looseFiles(const QString& root, const QStringList& paths);
QJsonObject pathReport(const QString& mod, const QStringList& paths, const QJsonObject& before, const QJsonObject& after,
                       const QJsonObject& files, const QJsonObject& providers);
}
