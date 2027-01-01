#pragma once
#include "host_signals.h"
#include "change.h"

namespace bridge::mods {
QFuture<QJsonObject> removalPreview(MOBase::IOrganizer& org, const QJsonObject& args, const Catalog& messages,
                                    const QJsonObject& config, const QJsonValue& busy);
QFuture<QJsonObject> remove(MOBase::IOrganizer& org, QMainWindow* window, HostSignals& hooks, const Change& change,
                            const QJsonObject& config, QObject* owner);
}
