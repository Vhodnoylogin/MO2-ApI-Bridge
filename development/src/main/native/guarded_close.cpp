#include "session.h"
#include "download_state.h"
#include <QTimer>
#include <windows.h>

namespace bridge {
namespace {
void validateClose(const QJsonObject& args) {
    bool valid = args.value("target") == "mo2" && args.value("action") == "close" &&
        args.value("iUnderstandTheRisk") == "yes-I-read-the-docs-and-accept-irreversible-changes" &&
        !args.contains("hwnd") && !args.contains("key");
    for (const auto* name : {"expectedServerBootId", "expectedInstance", "expectedProfile"})
        valid = valid && !args.value(name).toString().isEmpty();
    for (const auto* name : {"expectedPid", "expectedBirth", "expectedDownloadSeq", "expectedTickMs"})
        valid = valid && args.value(name).isDouble() && args.value(name).toInteger(-1) >= 0;
    if (!valid) throw std::invalid_argument("Explicit MO2 close requires acknowledgement, session and download identity");
}
}

bool Session::permitted(const QJsonObject& args, const Record& record, const QString& phase) {
    if (stopping) throw std::invalid_argument("Bridge stopping");
    expected(args, host.profile());
    const auto state = host.ping();
    if (!state.value("ok").toBool() || !state.value("busyKnown").toBool() || !state.value("busy").isNull())
        throw std::invalid_argument("MO2 busy or game unknown");
    if (api.running() || !host.canClose()) throw std::invalid_argument("Research or modal window active");
    host.refreshDownloads();
    const auto row = host.activity();
    const auto now = static_cast<qint64>(GetTickCount64());
    const auto tick = args.value("expectedTickMs").toInteger();
    const auto sequence = args.value("expectedDownloadSeq").toInteger();
    constexpr auto message = "MO2 download state changed, busy or unavailable";
    if (row.value("pid") != args.value("expectedPid") || row.value("pid").toInteger() != GetCurrentProcessId() ||
        !row.value("birth").toInteger() || row.value("birth") != args.value("expectedBirth") ||
        row.value("serverBootId") != options.boot || row.value("instanceId") != options.instance ||
        now < tick || now - tick > DownloadState::staleMs || !host.canClose()) throw std::invalid_argument(message);
    const auto status = row.value("state");
    if (record && !args.value("operationId").toString().isEmpty() &&
        sequence > 0 && sequence < row.value("seq").toInteger() &&
        (status == "busy" || status == "settling" || status == "idle" || row.value("reason") == "model-reset")) {
        record->deferClose(sequence, row, phase);
        return false;
    }
    if (status != "idle" || row.value("closeBlocked") != false || row.value("seq").toInteger() != sequence)
        throw std::invalid_argument(message);
    return true;
}

http::Reply Session::closeWindow(const QJsonObject& body, const Record& record) {
    validateClose(body);
    if (closeLease) throw std::invalid_argument("MO2 close already pending");
    const auto generation = mutations.readable();
    if (!generation) throw std::invalid_argument("Bridge mutation active");
    const bool accepted = permitted(body, record, "beforeSchedule");
    QJsonObject result{{"target", "mo2"}, {"requested", accepted}, {"shutdownObserved", false},
        {"pid", body.value("expectedPid")}, {"downloadSeq", body.value("expectedDownloadSeq")}};
    if (!accepted) {
        result.insert("applied", false);
        result.insert("reason", "downloadsChanged");
        return {200, result};
    }
    if (api.running() || stopping) throw std::invalid_argument("Research active or Bridge stopping");
    closeLease = mutations.acquire("mo2Close", options.boot, generation);
    if (!closeLease) throw std::invalid_argument("Bridge mutation changed during close");
    api.setClosing(true);
    QTimer::singleShot(150, Qt::PreciseTimer, this, [this, weak = std::weak_ptr(closeLease), body, record] {
        auto lease = weak.lock();
        if (!lease || closeLease != lease) return;
        QPointer<Session> self(this);
        try {
            if (permitted(body, record, "beforeQtClose") && self && closeLease == lease) host.closeWindow();
        } catch (...) {
            // Refuse after a late change. Never claim that a window was closed.
            record->stage("mo2CloseCancelled");
        }
        if (self && closeLease == lease) releaseClose();
    });
    return {200, result};
}

void Session::releaseClose() {
    api.setClosing(false);
    closeLease.reset();
}
}
