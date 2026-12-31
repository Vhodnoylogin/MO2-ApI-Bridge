#pragma once
#include <QJsonObject>
#include <QJsonArray>
#include <optional>
class QMainWindow;
namespace MOBase { class IOrganizer; }

namespace bridge { struct Change; }
namespace bridge::programs {
inline constexpr auto EditCache = "mo2aibridge-program-entries";
// The organizer and combo box are read on Qt. File reads and request resolution
// consume only copied values so they cannot call into MO2 from worker threads.
struct Sample {
    QString instance, profile, settings, game, selected;
    std::optional<QStringList> menu;
    QJsonArray defaults;
    std::optional<QJsonArray> recent;
    QJsonObject read(const QJsonArray* edited = nullptr) const;
};
Sample capture(MOBase::IOrganizer& host, QMainWindow* window);
struct Request {
    QString action, title;
    QJsonObject fields;
    explicit Request(const QJsonObject& body);
};
QJsonObject edit(MOBase::IOrganizer& host, QMainWindow* window, const Change& change);
QJsonObject preview(QJsonObject request, const QJsonObject& catalog, const QJsonValue& blocked);
}
