#pragma once
#include "environment_input.h"
#include "change.h"

class QMainWindow;
namespace MOBase { class IOrganizer; }
namespace bridge::environment {
using research::DirectoryId;

// This is not an MO2 "copy profile" dialog: the owned profile is populated
// without user saves, and policy is installed before the first activation.
class TestProfile {
    QString path;
    std::optional<DirectoryId> identity, saves;
    QSet<QString> files;
    QJsonObject projected;
    QStringList originalMods;
    QString localSavePath;
    QString sourceName;
    std::optional<research::FileStamp> generatedTweaks;
    void verifyTweaks() const;
public:
    QString name, original;
    QJsonObject donor, previous;
    bool exists() const { return identity.has_value(); }
    void create(const Layout& host, const Lease& lease, const QJsonObject& hashes);
    void verify(const Layout& host, const Lease& lease, bool beforeRun) const;
    void checkOriginal(const Layout& host) const;
    void noteDispatch() noexcept;
    void discard(const Layout& host);
    QJsonObject receipt() const;
};

void choose(MOBase::IOrganizer& org, QMainWindow* window, const Change& request, const QString& desired);
}
