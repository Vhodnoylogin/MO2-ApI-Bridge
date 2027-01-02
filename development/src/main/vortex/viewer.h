#pragma once
#include <QJsonObject>
#include <QFile>

namespace vortex {
int openReport(QString path, QJsonObject (*read)(QFile&));
}
