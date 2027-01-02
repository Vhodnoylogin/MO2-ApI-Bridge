#include "native_refresh.h"
#include <imoinfo.h>
#include <QDeadlineTimer>
#include <QPromise>
#include <QTimer>

namespace bridge {
namespace {
struct Observation : std::enable_shared_from_this<Observation> {
    std::shared_ptr<std::atomic<qint64>> serial;
    std::atomic<qint64> baseline = -1;
    QDeadlineTimer deadline;
    QPromise<QString> result;

    void tick(QObject* owner) {
        const auto mark = baseline.load();
        if (mark >= 0 && *serial > mark) result.addResult(QStringLiteral("observed"));
        else if (deadline.hasExpired()) result.addResult(QStringLiteral("timeout"));
        else if (!result.isCanceled()) {
            QTimer::singleShot(10, owner, [self = shared_from_this(), owner] { self->tick(owner); });
            return;
        }
        result.finish();
    }
};
}

bool RefreshClock::idle(MOBase::IOrganizer& host) {
    auto ready = std::make_shared<std::atomic_bool>(false);
    // The return value indicates registration, not whether the callback ran
    // synchronously. MO2 can signal idle without storing a new callback.
    host.onNextRefresh([ready] { *ready = true; }, true);
    return ready->load();
}

QFuture<QString> RefreshClock::begin(MOBase::IOrganizer& host, QObject* owner, int seconds) const {
    auto wait = std::make_shared<Observation>();
    wait->serial = serial;
    wait->deadline = QDeadlineTimer(qint64(seconds) * 1000);
    if (!registered || !host.onNextRefresh([weak = std::weak_ptr(wait)] {
            if (auto current = weak.lock()) current->baseline = current->serial->load();
        }, false)) throw std::invalid_argument("Native refresh callback unavailable");
    auto result = wait->result.future();
    wait->result.start();
    host.refresh(true);
    wait->tick(owner);
    return result;
}
}
