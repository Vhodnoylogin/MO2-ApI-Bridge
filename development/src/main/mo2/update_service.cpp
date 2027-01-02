#include "update_service.h"
#include "update_response.h"
#include <QElapsedTimer>
#include <QFutureWatcher>
#include <QPromise>
#include <QtConcurrent/QtConcurrentRun>
#include <algorithm>
#include <cmath>

namespace bridge::updates {
struct Service::Sweep {
    QElapsedTimer elapsed;
    QPromise<QJsonObject> promise;
    Snapshot snapshot;
    QJsonArray rows;
    QMap<Page,QJsonArray> files;
    qsizetype checked = 0;
    Sweep() {
        elapsed.start();
        promise.start();
    }
    const Target& target() const { return snapshot.targets.at(rows.size()); }
};

Service::Service(const QJsonObject& updates, Catalog catalog, Request substitute)
    : messages(std::move(catalog)), settings(updates), transport(std::move(substitute)),
      delay(int(std::ceil(std::clamp(updates.value("delaySec").toDouble(.5),0.,INT_MAX/1000.)*1000))),
      reserve(std::max(0,updates.value("quotaReserve").toInt(50))),
      stopAfter(std::max(1,updates.value("netFailsBeforeStop").toInt(5))),
      newer(std::max(1,updates.value("newerLimit").toInt(3))) {
    timer.setSingleShot(true);
    timer.setTimerType(Qt::PreciseTimer);
    connect(&timer,&QTimer::timeout,this,[this] {
        try { advance(); }
        catch (...) { if (!queue.isEmpty()) failed(queue.first()); }
    });
}

QFuture<QJsonObject> Service::run(Snapshot snapshot) {
    auto job = std::make_shared<Sweep>();
    return QtConcurrent::run([snapshot=std::move(snapshot)]() mutable {
        snapshot.index();
        return std::move(snapshot);
    }).then(this,[this,job](const Snapshot& result) {
        job->snapshot = result;
        queue.append(job);
        schedule();
        return job->promise.future();
    }).unwrap();
}

void Service::schedule() {
    if (!timer.isActive() && !processing && !queue.isEmpty()) timer.start(0);
}

void Service::advance() {
    if (queue.isEmpty() || processing) return;
    const auto job = queue.first();
    const auto& snapshot = job->snapshot;
    if (job->rows.size() == snapshot.targets.size()) return finish(job);
    if (!suspended.isEmpty() && !nextRequest.hasExpired()) return finish(job,suspended);
    suspended.clear();
    const auto& row = job->target();
    const auto& page = row.page;
    const auto refusal = [&](const QString& reason, const QString& verdict="ERROR") {
        auto card = row.card;
        card.insert("checked",false);
        card.insert("why",reason);
        card.insert("verdict",verdict);
        append(job,card);
    };
    if (row.card.value("missing").toBool())
        return refusal(messages("err.noSuchMod",{{"mod",row.card.value("mod").toString()}}));
    if (page.second <= 0) return refusal(messages("upd.noNexusId"),"NO-NEXUS-ID");
    if (snapshot.issues)
        return refusal("Local download inventory incomplete. Check the download folder before comparing file versions.");
    if (page.first.isEmpty())
        return consume(job,page,{0,{},{},messages("upd.noDomain",{{"game",row.card.value("game").toString()}})});
    if (job->files.contains(page)) {
        processing = true;
        const auto data = job->files.value(page);
        const auto target = row;
        (void)QtConcurrent::run([job,data,target,catalog=messages,limit=newer] {
            return job->snapshot.verdict(target,data,catalog,limit);
        }).then(this,[this,job](const QJsonObject& output) { append(job,output); })
          .onFailed(this,[this,job] { failed(job); });
        return;
    }
    // Account at dispatch. A reply that consumes the last available
    // request still has to reach all matching rows in its sweep.
    if (remaining >= 0 && remaining <= reserve)
        return finish(job,messages("upd.quotaLow",{{"left",QString::number(remaining)}}));
    if (!nextRequest.hasExpired()) {
        timer.start(int(std::min<qint64>(INT_MAX,nextRequest.remainingTime())));
        return;
    }
    if (remaining > 0) --remaining;
    nextRequest = QDeadlineTimer(delay,Qt::PreciseTimer);
    via = "api";
    processing = true;
    const auto timeout = snapshot.timeoutMs;
    auto result = transport ? transport(page,timeout) : send(page,timeout);
    // Destroying a QObject continuation context also cancels its chain. A
    // cancellation callback on the same context could enter failed() after
    // the queue member was destroyed. Disconnect the one-shot watcher
    // automatically with the service, even if the transport outlives it.
    auto* watcher = new QFutureWatcher<Reply>(this);
    connect(watcher,&QFutureWatcher<Reply>::finished,this,[this,job,page,watcher] {
        watcher->deleteLater();
        try {
            if (watcher->isCanceled()) return failed(job);
            consume(job,page,watcher->result());
        } catch (...) { failed(job); }
    });
    watcher->setFuture(result);
}

void Service::consume(const Work& job, const Page& page, const Reply& reply) {
    for (auto i = reply.quota.begin(); i != reply.quota.end(); ++i) quota.insert(i.key(),i.value());
    bool ok;
    const auto available = reply.quota.value("daily-remaining").toString().toLongLong(&ok);
    if (ok && available >= 0) remaining = remaining < 0 ? available : std::min(available,remaining);
    const auto status = reply.status;
    if (status) fails = 0;
    QString error = reply.error;
    bool stop = reply.stop;
    if (status == 401 || status == 403) {
        error = messages("upd.badKey",{{"code",QString::number(status)}});
        stop = true;
    } else if (status == 429) {
        const auto retry = reply.quota.value("retry-after").toString("?");
        error = messages("upd.rateLimited",{{"retry",retry}});
        const int seconds = retry.toInt(&ok);
        suspended = error;
        nextRequest = QDeadlineTimer(std::max<qint64>(delay,1000LL*(ok && seconds > 0 ? seconds : 60)),Qt::PreciseTimer);
        stop = true;
    } else if (!status && !stop && !page.first.isEmpty() && ++fails >= stopAfter) {
        error = messages("upd.networkDown",{{"fails",QString::number(fails)},{"error",error}});
        stop = true;
    } else if (status == 200 && error.isEmpty()) {
        // Parse untrusted responses off the organizer thread.
        (void)QtConcurrent::run([body=reply.body] { return parseFiles(body); })
            .then(this,[this,job,page](const std::optional<QJsonArray>& result) {
                if (!result) return consume(job,page,{200,{},{},messages("upd.badFileList")});
                job->files.insert(page,*result);
                processing = false;
                schedule();
            }).onFailed(this,[this,job] { failed(job); });
        return;
    }
    if (error.isEmpty()) error = "HTTP " + QString::number(status);
    auto card = job->target().card;
    card.insert("checked",false);
    card.insert("verdict","ERROR");
    card.insert("error",error);
    card.insert("why",stop ? error : messages("upd.failed",{{"error",error}}));
    if (stop) {
        job->rows.append(card);
        return finish(job,error);
    }
    append(job,card);
}

void Service::append(const Work& job, QJsonObject row) {
    job->checked += row.value("checked").toBool();
    job->rows.append(row);
    processing = false;
    schedule();
}

void Service::finish(const Work& job, const QString& stop) {
    const auto& snapshot = job->snapshot;
    const auto count = job->rows.size();
    QJsonObject out{{"count",count},{"mods",job->rows},{"checked",job->checked},{"stopped",stop},
        {"unchecked",snapshot.targets.size()-count},{"rule","files-and-dates, version labels are not ordered"},
        {"elapsedSec",std::round(job->elapsed.elapsed()/100.)/10.},{"quota",quota},
        {"via",via.isEmpty() ? "none" : via},{"downloadReadIssues",snapshot.issues},
        {"downloadsReadComplete",snapshot.issues == 0}};
    if (snapshot.all) {
        out.insert("offset",snapshot.offset);
        out.insert("limit",snapshot.limit);
        out.insert("total",snapshot.total);
        out.insert("more",snapshot.offset+count < snapshot.total);
    }
    queue.removeFirst();
    processing = false;
    schedule();
    job->promise.addResult(std::move(out));
    job->promise.finish();
}

void Service::failed(const Work& job) {
    if (queue.isEmpty() || queue.first() != job) return;
    const auto owned = queue.takeFirst();
    processing = false;
    schedule();
    owned->promise.setException(std::make_exception_ptr(std::runtime_error("Update request failed")));
    owned->promise.finish();
}
}
