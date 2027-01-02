#pragma once
#include <QJsonObject>
#include <optional>

namespace bridge {
struct DownloadCounts {
    int active{}, pending{}, paused{}, preexistingPaused{}, failed{}, unknown{};
    bool resetting{};
    bool operator==(const DownloadCounts&) const = default;
};

// The timer and the source model only update this from the host's Qt thread.
class DownloadState {
public:
    static constexpr qint64 quietMs = 1500;
    static constexpr qint64 staleMs = 5000;
    bool update(DownloadCounts counts, qint64 tick);
    QJsonObject snapshot(qint64 now) const;
    qint64 sequence() const { return seq; }
private:
    std::optional<qint64> quietStart;
    DownloadCounts counts;
    QString state;
    qint64 seq = 0, updated = 0;
};
}
