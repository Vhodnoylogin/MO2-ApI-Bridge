#pragma once
#include "session.h"
#include "native_refresh.h"
#include <QPointer>
#include <atomic>

class QMainWindow;
namespace MOBase { class IOrganizer; }

namespace bridge {
// Registered once for the lifetime of the MO2 plugin, not once per HTTP boot.
class HostSignals final : public QObject {
    QMutex lock;
    struct Run { int count = 0; bool mine = true; };
    QMap<QString, Run> launched;
    quint64 revision = 0;
    std::atomic<quint64> runEpoch{0};
    bool starting = false;
    bool observedRuns = false;
public:
    Events events;
    RefreshClock refresh;
    MutationGate mutations;
    explicit HostSignals(MOBase::IOrganizer& host, QObject* parent);
    QJsonValue busy(const QString& game, QMainWindow* window);
    QStringList pendingLaunches();
    quint64 runGeneration() const { return runEpoch.load(); }
    void resetLaunches();
    void* start(MOBase::IOrganizer& host, const QString& binary, const QStringList& args, const QString& cwd);
};

QJsonObject pingHost(MOBase::IOrganizer& host, QMainWindow* window, HostSignals& hooks);
QJsonObject hostRoots(MOBase::IOrganizer& host, const QString& mode);
}
