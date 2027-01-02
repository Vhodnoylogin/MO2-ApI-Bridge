#include "download_state.h"

namespace bridge {
bool DownloadState::update(DownloadCounts next, qint64 tick) {
    if (!seq || tick < updated || tick - updated > staleMs) quietStart.reset();
    if (next.resetting) next.unknown = qMax(1, next.unknown);
    QString value;
    if (next.active || next.pending) value = "busy";
    else if (next.unknown) value = "unknown";
    else if (next.failed) value = "failed";
    else if (next.paused) value = "paused";
    if (!value.isEmpty()) quietStart.reset();
    else {
        if (!quietStart) quietStart = tick;
        value = tick - *quietStart >= quietMs ? "idle" : "settling";
    }
    const bool changed = value != state || next != counts;
    if (changed) ++seq;
    state = value;
    counts = next;
    updated = tick;
    return changed;
}

QJsonObject DownloadState::snapshot(qint64 now) const {
    QJsonObject row{{"schema", "mo2-download-state/1"}};
    if (!seq || now < updated || now - updated > staleMs) {
        row.insert("state", "unknown");
        row.insert("closeBlocked", true);
        row.insert("reason", seq ? "stale" : "unavailable");
        return row;
    }
    row.insert("seq", seq);
    row.insert("updatedTickMs", updated);
    row.insert("state", state);
    row.insert("closeBlocked", state != "idle");
    row.insert("active", counts.active);
    row.insert("pending", counts.pending);
    row.insert("paused", counts.paused);
    row.insert("preexistingPaused", counts.preexistingPaused);
    row.insert("failed", counts.failed);
    row.insert("unknown", counts.unknown);
    if (counts.resetting && state == "unknown") row.insert("reason", "model-reset");
    return row;
}
}
