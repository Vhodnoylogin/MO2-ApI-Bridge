#pragma once
#include "environment_input.h"

namespace bridge::environment {
inline constexpr auto MaxOwnedPairs = 8;
inline constexpr auto OwnedSchema = "lease-save-pairs/1";

// NEW sessions start with one manager-owned probe, never a donor pair.
// Discovery is read-only. A pair enters the accepted set only after the
// game client correlates it with an event and confirms the entire snapshot.
class OwnedSaves final {
    struct File {
        research::FileStamp stamp;
        QString digest;
        bool operator==(const File&) const = default;
    };
    struct Snapshot {
        QMap<QString, File> files;
        QJsonArray pairs;
        bool operator==(const Snapshot&) const = default;
    };
    QString local, directory, lease, testRun, devbench, probe, marker, nonce;
    QString launch, confirmed, archive;
    research::DirectoryId owned{}, plugins{};
    std::optional<research::DirectoryId> results;
    QSet<QString> removed;
    Snapshot accepted;
    QMap<QString, File> preserved;
    Snapshot observe() const;
    Snapshot stable() const;
    void preserve();
    void remaining() const;
    OwnedSaves() = default;
public:
    struct Removal;
    using Claim = std::shared_ptr<Removal>;
    static std::shared_ptr<OwnedSaves> create(const Layout& layout, const Lease& lease, const QString& profile,
                                               const QString& local, research::DirectoryId saves,
                                               const QString& devbenchSha256);
    void requireLaunch(const QString& operation, const QString& run) const;
    void dispatched(const QString& operation) noexcept;
    bool pending() const { return launch != confirmed; }
    QString operation() const { return launch; }
    QJsonObject receipt(bool restored = false) const;
    QJsonObject candidates() const;
    std::shared_ptr<OwnedSaves> checkpoint(const QString& operation, const QJsonArray& pairs) const;
    void check() const;
    void audit() const;
    Claim claim();
    void discard(const Claim& claim);
};
}
