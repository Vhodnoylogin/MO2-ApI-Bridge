#pragma once
#include "change.h"
class QMainWindow;
namespace MOBase { class IOrganizer; }

namespace bridge::profiles {
void registerTemporary(QMainWindow* window, const QString& name, bool add, const Catalog& messages);
QJsonObject capabilities(const Catalog& messages);
QJsonObject apply(MOBase::IOrganizer& org, QMainWindow* window, const Change& change, const QJsonObject& config);
}
