#pragma once
#include "profile_saves.h"
#include "owned_saves.h"
#include "profile_screenshots.h"
#include "environment_resources.h"
#include "profile_selection.h"
#include "change.h"

class QMainWindow;
namespace MOBase { class IOrganizer; }
namespace bridge::environment {
using research::DirectoryId;

// A single launch in the selected, temporary profile. Neither path nor
// digest is accepted from the caller.
struct LaunchedPluginList {
    QString directory;
    DirectoryId owner;
    research::FileStamp before;
    QString sha256;
    QString returnAfterExit(qint64 born, qint64 exited) const;
    void verify() const;
};

// Install the isolation policy before first activation. Only an explicitly
// pinned pair can populate the initially empty local saves directory.
class TestProfile {
    QString path;
    std::optional<DirectoryId> identity, saves;
    QSet<QString> files;
    std::optional<QMap<QString, research::FileStamp>> remainingDocuments;
    QMap<QString, QList<QByteArray>> projected;
    QJsonArray wandInputs;
    QStringList originalMods;
    QString localSavePath;
    QString sourceName;
    std::optional<research::FileStamp> generatedTweaks;
    void verifyTweaks() const;
    void projectPreferences(QMap<QString, QByteArray>& inputs, const Layout& host, const Lease& lease);
    void verifyPreferences(const Lease& lease, bool beforeRun) const;
    void checkWandSource(const Layout& host) const;
    void checkOverrides(const QMap<QString, QByteArray>& inputs) const;
    void verifyOverrideReturn() const;
public:
    QString name, original;
    bool activationHand = false;
    std::optional<SaveFixture> fixture;
    std::shared_ptr<OwnedSaves> ownedSaves;
    std::shared_ptr<ScreenGuard> screenshots;
    std::optional<Reduction> reduction;
    std::optional<Calibration> calibration;
    void prepareSaves(const Layout& host, const QString& devbenchSha256);
    void stageFixture(const Layout& host, const SaveSpec& spec);
    QJsonObject donor, previous;
    bool exists() const { return identity.has_value(); }
    void create(const Layout& host, const Lease& lease, const QJsonObject& hashes,
                const std::optional<Selection>& selection = {}, const QStringList& primary = {});
    void verify(const Layout& host, const Lease& lease, bool beforeRun) const;
    void checkActiveMods(const QStringList& highestFirst) const;
    void checkOriginal(const Layout& host) const;
    LaunchedPluginList pinPlugins(const Proof& prepared) const;
    void noteDispatch() noexcept;
    void discard(const Layout& host, const SaveFixture::Claim& claim = {}, const OwnedSaves::Claim& generated = {});
    QJsonObject receipt() const;
};

void choose(MOBase::IOrganizer& org, QMainWindow* window, const Change& request, const QString& desired);
}
