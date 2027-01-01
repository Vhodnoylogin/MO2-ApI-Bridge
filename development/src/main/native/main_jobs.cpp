#include "main_jobs.h"
#include <QDeadlineTimer>
#include <QTimer>
#include <QException>

namespace bridge {
namespace {
http::Reply failure(std::exception_ptr error) {
    // QtConcurrent wraps exceptions from worker threads in QUnhandledException.
    // Preserve the same client error for native, queued and background reads.
    while (error) {
        try { std::rethrow_exception(error); }
        catch (const QUnhandledException& e) { error = e.exception(); }
        catch (const std::invalid_argument& e) {
            return http::Reply::error(400, QString::fromUtf8(e.what()), "badRequest");
        }
        catch (...) { break; }
    }
    return http::Reply::error(500, "Bridge job failed", "bridgeFailure");
}

QFuture<http::Reply> run(const MainJobs::Async& task) {
    try {
        return task().onFailed([](const QUnhandledException& e) { return failure(e.exception()); })
                     .onFailed([](const std::invalid_argument& e) {
                         return http::Reply::error(400, QString::fromUtf8(e.what()), "badRequest");
                     });
    } catch (...) { return ready(failure(std::current_exception())); }
}

struct Job {
    const QString id;
    const QDeadlineTimer deadline;
    MainJobs::Async task;
    MutationGate::Hold lease;
    Record operation;
    Response response;
    QString status = "queued";
    QJsonValue result;
    QString error;
    bool polled = false;

    Job(QString id, int timeout, MainJobs::Async task, MutationGate::Hold lease, Record operation)
        : id(std::move(id)), deadline(qMax(0, timeout), Qt::PreciseTimer), task(std::move(task)),
          lease(std::move(lease)), operation(std::move(operation)) {}

    bool done() const { return status != "queued" && status != "running"; }
    QJsonObject snapshot(bool includeResult = true) const {
        QJsonObject row{{"id", id}, {"state", status}, {"terminal", done()}};
        if (!error.isEmpty()) row.insert("error", error);
        else if (includeResult && status == "succeeded") row.insert("result", result);
        return row;
    }
    void publish(const char* stage) const {
        if (operation) operation->nativeStage(stage, snapshot(false));
    }
};
}

struct MainJobs::State : std::enable_shared_from_this<State> {
    using Entry = std::shared_ptr<Job>;
    QString boot;
    Catalog messages;
    int limit = 0;
    QMutex lock;
    QMap<QString, Entry> jobs;
    QList<QString> ordered;
    bool stopped = false, drain = false;
    bool blocked(const MutationGate::Hold& lease) const {
        return stopped && !(drain && lease && lease->boot == boot);
    }
    void erase(const QString& key) {
        ordered.removeOne(key);
        jobs.remove(key);
    }
    void timeout(const Entry& job, bool closing = false) {
        QMutexLocker guard(&lock);
        if (job->done() || (closing && !blocked(job->lease))) return;
        if (job->status == "queued") {
            job->status = "cancelled";
            job->task = {};
            job->lease.reset();
            job->publish("nativeCancelled");
            const auto snapshot = job->snapshot();
            guard.unlock();
            job->response.finish({504, QJsonObject{{"error", messages("err.queueExpired")},
                {"code", "queueExpired"}, {"job", snapshot}}});
        } else if (!closing && !job->operation) {
            // A queued read can expire. A started call cannot be abandoned
            // in the middle of an organizer operation.
            job->polled = true;
            const auto snapshot = job->snapshot();
            guard.unlock();
            job->response.finish({202, QJsonObject{{"pending", true}, {"job", snapshot}}});
        }
    }
    void execute(const Entry& job) {
        QMutexLocker guard(&lock);
        if (job->status != "queued") return;
        if (blocked(job->lease) || job->deadline.hasExpired()) {
            guard.unlock();
            return timeout(job);
        }
        job->status = "running";
        job->publish("nativeRunning");
        auto task = std::move(job->task);
        guard.unlock();
        auto future = run(task);
        task = {};
        auto complete = [self = shared_from_this(), job](http::Reply reply) { self->finish(job, std::move(reply)); };
        auto failure = [complete] { complete(http::Reply::error(500, "Bridge job failed", "bridgeFailure")); };
        future.then(QtFuture::Launch::Sync, complete).onFailed(failure).onCanceled(failure);
    }
    void finish(const Entry& job, http::Reply result) {
        QMutexLocker guard(&lock);
        if (job->done()) return;
        if (result.status >= 400) {
            job->error = result.payload.toObject().value("error").toString();
            job->status = "failed";
        } else {
            job->status = "succeeded";
            job->result = result.payload;
        }
        job->lease.reset();
        job->publish("nativeFinished");
        if (!job->operation && !job->polled) erase(job->id);
        guard.unlock();
        job->response.finish(std::move(result));
    }
};

MainJobs::MainJobs(QObject& receiver, QString boot, Catalog messages, int limit)
    : state(std::make_shared<State>()), target(receiver) {
    state->boot = std::move(boot);
    state->messages = std::move(messages);
    state->limit = limit;
}

QFuture<http::Reply> MainJobs::submit(Task task, int timeout, Record record, MutationGate::Hold hold) {
    return submitAsync([task = std::move(task)] { return ready(task()); }, timeout, std::move(record), std::move(hold));
}

QFuture<http::Reply> MainJobs::submitAsync(Async task, int timeout, Record record, MutationGate::Hold hold) {
    QMutexLocker guard(&state->lock);
    if (state->blocked(hold)) return ready(http::Reply::error(500, state->messages("err.runnerClosed"), "bridgeFailure"));
    if (target.thread() == QThread::currentThread()) {
        guard.unlock();
        return run(task);
    }
    if (state->jobs.size() >= state->limit) {
        auto prior = std::find_if(state->ordered.cbegin(), state->ordered.cend(),
            [&](const QString& key) { return state->jobs.value(key)->done(); });
        if (prior == state->ordered.cend())
            return ready(http::Reply::error(500, state->messages("err.operationCapacity"), "bridgeFailure"));
        const auto key = *prior;
        state->erase(key);
    }
    const auto job = std::make_shared<Job>(state->boot + ":job:" + identifier(), timeout,
                                           std::move(task), std::move(hold), std::move(record));
    state->jobs.insert(job->id, job);
    state->ordered.append(job->id);
    job->publish("nativeQueued");
    auto reply = job->response.future();
    guard.unlock();
    QTimer::singleShot(qMax(0, timeout), Qt::PreciseTimer, [weak = std::weak_ptr(state), entry = std::weak_ptr(job)] {
        if (auto owner = weak.lock())
            if (auto prior = entry.lock()) owner->timeout(prior);
    });
    if (!QMetaObject::invokeMethod(&target, [owner = state, job] { owner->execute(job); }, Qt::QueuedConnection))
        state->timeout(job);
    return reply;
}

http::Reply MainJobs::status(const QString& id) const {
    QMutexLocker guard(&state->lock);
    if (const auto job = state->jobs.value(id)) return {200, job->snapshot()};
    return http::Reply::error(400, state->messages("err.noOperation", {{"id", id}}), "badRequest");
}

void MainJobs::close(bool drain) {
    QMutexLocker guard(&state->lock);
    state->stopped = true;
    state->drain = drain;
    const auto jobs = state->jobs.values();
    guard.unlock();
    for (const auto& job : jobs) state->timeout(job, true);
}
MainJobs::~MainJobs() { close(); }
}
