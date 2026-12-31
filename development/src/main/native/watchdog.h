#pragma once
#include "environment_input.h"
#include <functional>

namespace bridge::environment::watchdog {
inline constexpr auto Schema = "fw-sort/1";

// The manager owns routing. Bridge only admits fresh inputs, proves the
// manager's result, and keeps disposable-profile output out of live mods.
class Files {
    QString lease, metadata, modlist, staging, archivePath;
    QStringList destinations;
    QByteArray order;
    std::optional<QByteArray> previous;
    QMap<QString, research::DirectoryId> roots;
    QJsonObject binding, inputs, staged;
    QMap<QString, research::FileStamp> identities;
    std::optional<QByteArray> stagingMetadata;
    QMap<QString, Inventory> prior;
    void checkBoundary() const;
    void verifyPayload(const QString& path, const QJsonObject& expected, bool runtime) const;
    void verifyInputs() const;
    QString archive(const QMap<QString, Inventory>& moved, const Inventory& records);
public:
    const Layout host;
    Files(const Layout& layout, const QString& leaseId);
    bool collect(qint64 started, qint64 exited);
    void confirmDrained() const;
    const QString& recoveryDirectory() const { return archivePath; }
    using Invoke = std::function<void(bool staging)>;
    QJsonObject sort(const Invoke& invoke);
};
QJsonObject invoke(QMainWindow* main, Files& files, const std::function<void()>& check);
}
