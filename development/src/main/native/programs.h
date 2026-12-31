#pragma once
#include <QJsonObject>
#include <QJsonArray>
#include <optional>
class QMainWindow;
namespace MOBase { class IOrganizer; }

namespace bridge::programs {
// The organizer and combo box are read on Qt. File reads and request resolution
// consume only copied values so they cannot call into MO2 from worker threads.
struct Sample {
    QString instance, profile, settings, game, selected;
    std::optional<QStringList> menu;
    QJsonArray defaults;
    QJsonObject read(const QJsonArray* edited = nullptr) const;
};
Sample capture(MOBase::IOrganizer& host, QMainWindow* window);
QJsonObject preview(QJsonObject request, const QJsonObject& catalog, const QJsonValue& blocked);
}
