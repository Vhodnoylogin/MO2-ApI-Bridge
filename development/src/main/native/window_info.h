#pragma once
#include <QJsonObject>
#include <functional>

namespace bridge::windows {
QJsonValue dialogsActive();
QJsonObject dialogs();
QJsonObject inspect(quint32 pid);
QJsonObject act(const QJsonObject& body, quintptr main, const std::function<bool(quint32)>& owns);
}
