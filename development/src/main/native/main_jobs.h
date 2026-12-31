#pragma once
#include "operations.h"

namespace bridge {
class MainJobs final {
    struct State;
    std::shared_ptr<State> state;
    QObject& target;
public:
    using Task = std::function<http::Reply()>;
    using Async = std::function<QFuture<http::Reply>()>;
    // target outlives the listener, is destroyed on the Qt thread and owns
    // all queued callbacks. A lease outlives any started native action.
    MainJobs(QObject& target, QString boot, Catalog messages, int limit = 4096);
    ~MainJobs();
    Q_DISABLE_COPY_MOVE(MainJobs)
    QFuture<http::Reply> submit(Task task, int timeoutMs, Record operation = {}, MutationGate::Hold lease = {});
    QFuture<http::Reply> submitAsync(Async task, int timeoutMs, Record operation = {}, MutationGate::Hold lease = {});
    http::Reply status(const QString& id) const;
    void close(bool drain = false);
};
}
