#pragma once
#include "host_config.h"
#include "launch_registry.h"
#include "environment_service.h"
#include "host_signals.h"
#include "download_monitor.h"
#include "organizer_read.h"
#include "research_window.h"
#include <QMainWindow>

namespace bridge {
class HostController final : public QObject {
    MOBase::IOrganizer& host;
    Catalog messages;
    QPointer<QMainWindow> window;
    QPointer<ProfileAnalysis> analysis;
    HostSignals hooks;
    OutcomeTable retired;
    std::unique_ptr<DownloadMonitor> downloads;
    std::unique_ptr<OrganizerRead> reader;
    std::unique_ptr<environment::Service> environmentService;
    std::unique_ptr<process::Registry> launches;
    std::unique_ptr<Session> session;
    QFuture<QJsonObject> run(const Change& change, int timeout);
    Credential full, research, observer;
    int port = 0;
    bool quitting = false;
    Host bind(const HostConfig& config);
    void start();
    void stop();
    void showAnalysis();
    void ready(QMainWindow* main);
public:
    HostController(MOBase::IOrganizer& organizer, Catalog catalog, QObject* parent);
    ~HostController() override;
    void display();
};
}
