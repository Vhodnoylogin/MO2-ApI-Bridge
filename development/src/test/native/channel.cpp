#include "download_channel.h"
#include "download_state.h"
#include <QJsonDocument>
#include <cstdlib>
#include <iostream>
#include <string>

using namespace bridge;

int main() {
    DownloadState state;
    auto check = [&](DownloadCounts counts, qint64 tick, QString status, qint64 sequence) {
        state.update(counts, tick);
        const auto row = state.snapshot(tick);
        if (row["state"] != status || row["closeBlocked"].toBool() != (status != "idle") ||
            row["seq"].toInteger() != sequence) std::exit(10);
    };
    if (state.snapshot(0)["reason"] != "unavailable") return 11;
    check({}, 0, "settling", 1);
    check({}, 1499, "settling", 1);
    check({}, 1500, "idle", 2);
    check({.active=2}, 1501, "busy", 3);
    check({.active=1}, 1502, "busy", 4);
    check({.pending=1, .failed=1}, 1503, "busy", 5);
    check({.failed=1, .unknown=1}, 1504, "unknown", 6);
    check({.paused=1, .failed=1}, 1505, "failed", 7);
    check({.paused=1}, 1506, "paused", 8);
    check({.resetting=true}, 1507, "unknown", 9);
    if (state.snapshot(1507)["reason"] != "model-reset") return 12;
    check({.preexistingPaused=1}, 1508, "settling", 10);
    check({.preexistingPaused=1}, 3008, "idle", 11);
    if (state.snapshot(8009)["reason"] != "stale") return 13;
    check({}, 8009, "settling", 12);
    check({}, 2, "settling", 12);

    const QString id(64, 'a'), boot(32, 'b');
    DownloadChannel channel(id, boot);
    if (!channel.birth() || DownloadChannel(id, boot).birth()) return 14;
    const auto birth = channel.birth();
    DownloadState live;
    std::string line;
    while (std::getline(std::cin, line)) {
        const auto tick = channel.now();
        live.update({.active = line == "busy" ? 1 : 0}, tick);
        auto row = live.snapshot(tick);
        if (line == "overflow") row.insert("extra", QString(2048, 'x'));
        if (channel.publish(row) == (line == "overflow")) return 15;
        std::cout << birth << ' ' << live.sequence() << std::endl;
    }
}
