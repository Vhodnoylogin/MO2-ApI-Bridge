#pragma once
#include "environment_host.h"
#include "process_tree.h"
namespace bridge::process { class Launch; }


namespace bridge::environment {
namespace watchdog { class Files; }
// One process-bound lease. Only a matching restore may release a blocked
// record. A failed read can never grant the caller permission to launch.
class Service final : public QObject {
    struct Assignment;
    struct Sorting;
    std::shared_ptr<Sorting> sorting;
    using Ticket = std::shared_ptr<Assignment>;
    using Writer = std::optional<Change>;
    Adapter ui;
    QString instance, boot, resourceDirectory;
    int capacity;
    Catalog messages;
    Ticket current;
    QSet<QString> retired;
    QJsonObject last;
    bool inspecting = false;

    void follow(const Ticket& ticket, int stable);
    void watch(const std::shared_ptr<Sorting>& job);
    void sorted(const std::shared_ptr<Sorting>& job, QJsonObject result, const QString& error = {});
    void finish(const Ticket& ticket, const MutationGate::Hold& hold);
    void check(const Ticket& ticket, const Writer& writer) const;
    QJsonObject status(const Ticket& ticket, QString state, QJsonObject evidence = {}) const;
    QJsonObject blocked(const Ticket& ticket, const QString& why, bool recovery) const;
    QFuture<bool> settled();
    void checkActivation(const Ticket& ticket, const QJsonObject& order) const;
    QFuture<QJsonObject> inspectNow(const Ticket& ticket, const Writer& writer, bool initial);
    QFuture<QJsonObject> prepare(const Ticket& ticket, const Change& change);
    QFuture<QJsonObject> createCopy(const Ticket& ticket, const Change& change);
    QFuture<QJsonObject> checkpoint(const Ticket& ticket, const Change& change, const Options& request);
    QJsonObject waiting(const Ticket& ticket, const QJsonObject& observation = {}) const;
    QFuture<QJsonObject> candidates(const QJsonObject& query);
    QFuture<QJsonObject> restore(const Ticket& ticket, const Change& change);
    QFuture<QJsonObject> release(const Ticket& ticket, const Change& change, const QString& failure);
public:
    Service(Adapter adapter, const SessionOptions& options, QObject* parent);
    void noteDispatch(const Change& change, const std::shared_ptr<process::Launch>& launch) noexcept;
    void sortAfterExit(std::shared_ptr<watchdog::Files> files, const std::shared_ptr<process::Launch>& launch,
                       QMainWindow* main, std::function<bool()> unchanged);
    bool returning() const;
    bool activeLaunch(const QString& lease, const QString& profile, const QString& record) const;
    bool owned() const { return bool(current); }
    bool reserved() const { return owned() || returning(); }
    QFuture<QJsonObject> read(const QJsonObject& query);
    QFuture<QJsonObject> authorize(const Change& change, const QJsonObject& request);
    QFuture<QJsonObject> apply(const Change& change);
};
}
