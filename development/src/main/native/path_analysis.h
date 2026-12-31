#pragma once
#include <QFuture>
#include <QJsonObject>
#include <QThreadPool>
#include <functional>
#include <optional>

namespace bridge::inventory {
struct PathSample {
    QJsonObject state, providers;
};
using CapturePaths = std::function<PathSample(bool initial)>;

// Capture on the organizer thread on both sides of a disk-only pool task.
QFuture<QJsonObject> analyzeBatch(QObject& owner, QThreadPool& pool, const QString& mod,
                                  const QStringList& paths, const CapturePaths& capture);
QJsonObject pathReport(const QString& mod, const QStringList& paths, const PathSample& before,
                       const std::optional<PathSample>& after, const QJsonObject& files);
}
