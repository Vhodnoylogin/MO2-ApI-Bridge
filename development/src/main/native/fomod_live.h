#pragma once
#include "archive_scan.h"
#include <QFuture>

namespace MOBase { class IOrganizer; }
namespace bridge::fomod {
QFuture<QJsonObject> review(MOBase::IOrganizer& host, QObject* context, std::shared_ptr<install::ArchiveCache> cache,
                            const QString& route, const QJsonObject& request, const Catalog& messages);
}
