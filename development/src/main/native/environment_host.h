#pragma once
#include "managed_profile.h"

namespace bridge {
class OrganizerRead;
class HostSignals;
struct HostConfig;
struct SessionOptions;
struct Host;
}

namespace bridge::environment {
Layout capture(MOBase::IOrganizer& host, QMainWindow* window, const QString& instance, const QString& boot);
bool available(MOBase::IOrganizer& host, QMainWindow* window, HostSignals& hooks);
struct PassiveSettings {
    QMap<QString, QVariant> changed;
    void suspend(MOBase::IOrganizer& host, const Layout& layout);
    void restore(MOBase::IOrganizer& host);
};
struct Options {
    Lease lease;
    QString target;
    QJsonObject order;
    QJsonArray pins;
    std::optional<SaveSpec> fixture;
    std::optional<Selection> selection;
    Requirements requirements;
    QJsonObject calibration;
    QJsonArray plugins;
    QString devbench, launch;
    bool screenshots = false;
    bool activationHand = false;
    bool protectConfigs = false;
    bool originalSaves = false;
    QJsonArray pairs;
};
Options parse(const Change& change, int capacity);
void pinDevbench(QJsonArray& pins, const QString& digest, int capacity);
// The service controls the lease and file policy. Only the adapter calls
// UIBase or touches the main window. All callbacks execute on Qt.
using Verify = std::function<QFuture<QJsonObject>(const QJsonObject&, const Change*)>;
struct Adapter {
    MutationGate& mutations;
    std::function<QString()> profile;
    std::function<QStringList()> primary;
    // Always return managed mods in saved (highest-first) priority order.
    // Reductions and explicit load order assertions also use the live plugin list.
    std::function<Activation(bool includePlugins)> activation;
    std::function<bool()> idle;
    std::function<Layout()> sample;
    std::function<QJsonObject()> order;
    Verify verify;
    std::function<void(PassiveSettings&, const Layout&)> suspend;
    std::function<void(PassiveSettings&)> resume;
    std::function<void(const QString&, bool, const Catalog&)> registration;
    std::function<void(const Change&, const QString&)> select;
    std::function<void(const Layout&)> persistSelection;
    qint64 verifyBytes;
    std::function<QString()> documents;
};
Adapter organizerAdapter(MOBase::IOrganizer& host, QMainWindow* main, HostSignals& hooks,
                         OrganizerRead& reader, const HostConfig& config);
void capabilities(SessionOptions& options, const QString& game);
void routes(Host& bindings);
QJsonObject sourceOrder(const Layout& host, const QString& source, const Catalog& messages,
                        QJsonObject* devbench = nullptr);
QFuture<QJsonArray> mappings(const Verify& verify, const Layout& host, const QJsonArray& paths, const Change* writer);
QFuture<QJsonObject> vfs(const Verify& verify, const Layout& host, const QJsonArray& pins, const Change* writer);
}
