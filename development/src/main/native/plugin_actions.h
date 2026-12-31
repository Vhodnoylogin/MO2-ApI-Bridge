#pragma once
#include "change.h"
#include "native_refresh.h"

namespace bridge::order {
// Preview calls have no mutation authority. A confirmed edit is always
// planned again from the current organizer and the current profile files.
QJsonObject activation(MOBase::IOrganizer& org, const QJsonObject& args, const Catalog& messages,
                       const Change* change = nullptr);
QJsonObject previewOrder(MOBase::IOrganizer& org, const QJsonObject& args, const Catalog& messages, int limit);
QFuture<QJsonObject> applyOrder(MOBase::IOrganizer& org, const Change& change, const QJsonObject& settings,
                                const RefreshClock& refresh, QObject* owner, std::function<bool()> idle);
}
