#pragma once
#include "change.h"
#include "native_refresh.h"

namespace bridge::mods {
QString folderName(const QString& name, const Catalog& messages);
QFuture<QJsonObject> apply(MOBase::IOrganizer& org, const Change& change, const QJsonObject& config,
                           RefreshClock& clock, QObject* owner);
QJsonObject preview(MOBase::IOrganizer& org, const QJsonObject& args, const Catalog& messages,
                    const QJsonValue& busy, int limit);
}
