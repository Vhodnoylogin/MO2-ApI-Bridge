#pragma once
#include <QJsonObject>

namespace bridge::windows {
QJsonObject dialogs();
QJsonObject inspect(quint32 pid);
}
