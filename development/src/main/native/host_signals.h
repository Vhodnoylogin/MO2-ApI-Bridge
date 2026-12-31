#pragma once
#include "session.h"
#include "native_refresh.h"
#include <QPointer>

class QMainWindow;
namespace MOBase { class IOrganizer; }

namespace bridge {
// Registered once for the lifetime of the MO2 plugin, not once per HTTP boot.
class HostSignals final : public QObject {
    QMutex lock;
    QMap<QString, int> launched;
    bool observedRuns = false;
public:
    Events events;
    RefreshClock refresh;
    MutationGate mutations;
    explicit HostSignals(MOBase::IOrganizer& host, QObject* parent);
    QJsonValue busy(const QString& game, QMainWindow* window);
    QStringList pendingLaunches();
    void resetLaunches();
};

QJsonObject pingHost(MOBase::IOrganizer& host, QMainWindow* window, HostSignals& hooks);
QJsonObject hostRoots(MOBase::IOrganizer& host, const QString& mode);
}
