#pragma once
#include <QFuture>
#include <memory>
#include <atomic>
namespace MOBase { class IOrganizer; }

namespace bridge {
// One counter per MO2 session. A directory callback alone does not guarantee
// that the plugin list and its load order have been recomputed.
class RefreshClock {
    std::shared_ptr<std::atomic<qint64>> serial = std::make_shared<std::atomic<qint64>>(0);
    bool registered = false;
public:
    void connected(bool ok) { registered = ok; }
    void refreshed() { ++*serial; }
    bool available() const { return registered; }
    static bool idle(MOBase::IOrganizer& host);
    QFuture<QString> begin(MOBase::IOrganizer& host, QObject* owner, int seconds) const;
};
}
