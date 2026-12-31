#pragma once
#include "environment_host.h"
#include "process_tree.h"
#include <QPointer>

namespace bridge {
struct HostConfig;
}

namespace bridge::environment {
// One process-bound lease. Only a matching restore may release a blocked
// record. A failed read can never grant the caller permission to launch.
class Service final : public QObject {
    struct Assignment;
    using Ticket = std::shared_ptr<Assignment>;
    using Writer = std::optional<Change>;
    MOBase::IOrganizer& host;
    QPointer<QMainWindow> window;
    HostSignals& hooks;
    OrganizerRead& reader;
    QString instance, boot;
    int capacity, timeout;
    qint64 budget;
    Ticket current;
    QSet<QString> retired;
    QJsonObject last;
    bool inspecting = false;

    Layout sample() const;
    void follow(const Ticket& ticket, int stable);
    void finish(const Ticket& ticket, const MutationGate::Hold& hold);
    void check(const Ticket& ticket, const Writer& writer) const;
    QJsonObject status(const Ticket& ticket, QString state, QJsonObject evidence = {}) const;
    QJsonObject blocked(const Ticket& ticket, const QString& why, bool recovery) const;
    QFuture<bool> settled();
    QFuture<QJsonObject> inspectNow(const Ticket& ticket, const Writer& writer, bool initial);
    QFuture<QJsonObject> prepare(const Ticket& ticket, const Change& change);
    QFuture<QJsonObject> restore(const Ticket& ticket, const Change& change);
    QFuture<QJsonObject> release(const Ticket& ticket, const Change& change, const QString& failure);
public:
    Service(MOBase::IOrganizer& host, QMainWindow* window, HostSignals& hooks, OrganizerRead& reader,
            const HostConfig& config, QObject* parent);
    void noteDispatch(const Change& change, const process::Reference& process) noexcept;
    bool returning() const;
    bool owned() const { return bool(current); }
    QFuture<QJsonObject> read();
    QFuture<QJsonObject> authorize(const Change& change, const QJsonObject& request);
    QFuture<QJsonObject> apply(const Change& change);
};
}
