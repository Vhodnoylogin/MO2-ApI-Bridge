#pragma once
#include "download_channel.h"
#include "download_state.h"
#include <QAbstractItemModel>
#include <QMutex>
#include <QPointer>
#include <QSet>
#include <QTimer>
#include <functional>

class QMainWindow;
namespace MOBase { class IOrganizer; }

namespace bridge {
bool completedDownloadLabel(const QString& label);
QAbstractItemModel* downloadModel(QMainWindow* window, const QString& version);

// Identifies strictly empty, unique, unchanged pauses from before process start.
// Once a row changes identity or resumes, it can never be exempted again.
class DownloadRows {
public:
    using Identity = std::function<QString(int)>;
    DownloadCounts scan(const QAbstractItemModel& model, const Identity& pauseKey);
    bool differs(const QAbstractItemModel& model, int first, int last) const;
    void invalidate() { initial.emplace(); }
private:
    std::optional<QSet<QString>> initial;
    QList<QString> lastLabels;
};

class DownloadMonitor final : public QObject {
public:
    DownloadMonitor(MOBase::IOrganizer& organizer, QMainWindow* main, QString instance,
                    QString boot, QObject* parent, std::function<void(const QJsonObject&)> changed = {});
    void refresh();
    QJsonObject snapshot() const;
private:
    void connectModel(QAbstractItemModel* model);
    void observe(DownloadCounts counts);
    MOBase::IOrganizer& organizer;
    QPointer<QMainWindow> window;
    QPointer<QAbstractItemModel> source;
    DownloadChannel channel;
    std::function<void(const QJsonObject&)> changed;
    mutable QMutex lock;
    DownloadState state;
    DownloadRows rows;
    bool resetting = false;
    QTimer heartbeat;
};
}
