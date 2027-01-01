#pragma once
#include "archive_scan.h"
#include "change.h"
#include "host_signals.h"
#include <QMainWindow>

namespace bridge::install {
struct Refusal : std::runtime_error {
    QString reason, check, state;
    QJsonObject receipt;
    Refusal(const QString& reason, const QString& check="context", const QString& state="unavailable", QJsonObject receipt={})
        : std::runtime_error(reason.toStdString()), reason(reason), check(check), state(state), receipt(std::move(receipt)) {}
};
struct Input {
    QString name, path;
    QJsonArray files;
    Input(const QJsonObject& body, const Catalog& messages);
};
struct Target {
    QJsonObject identity;
    QString path;
    bool exists;
};
struct Payload {
    QJsonObject delta;
    QJsonArray mismatches;
    qsizetype mismatchCount = 0;
    bool stable = false;
    bool exact() const {
        return delta.value("missingCount") == 0 && delta.value("extraCount") == 0;
    }
};
Payload payload(const QString& target, const QJsonArray& manifest, int limit);

// Copies of this value can cross Qt continuation boundaries. Only the
// worker inputs (paths, JSON and the archive cache) are sent to the pool.
struct Manager {
    MOBase::IOrganizer& host;
    QPointer<QMainWindow> window;
    HostSignals& hooks;
    QObject* context;
    QString instance, boot;
    Catalog messages;
    int limit;
    std::shared_ptr<ArchiveCache> cache;
    std::function<QJsonObject(const QString&)> operation;

    void idle() const;
    Target target(const QString& name, bool readiness, const Change* write = nullptr) const;
    QJsonObject companion(const QJsonObject& task) const;
    QJsonObject download(const QString& path, bool refresh, bool requireInstalled) const;
    QFuture<QJsonObject> audit(const QString& route, const QJsonObject& body) const;
    QFuture<QJsonObject> install(const Change& change) const;
};
}
