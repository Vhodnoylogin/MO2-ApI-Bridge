#pragma once
#include "environment_input.h"

namespace bridge::environment {
inline constexpr auto MaxOwnedPairs = 8;
inline constexpr auto OwnedSchema = "client-save-pairs/2";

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
    QString local, testRun, devbench, probe, marker, nonce;
    QString launch, confirmed;
    research::DirectoryId owned{};
    QSet<QString> removed;
    Snapshot accepted;
    Snapshot observe() const;
    Snapshot stable() const;
    void remaining() const;
    OwnedSaves() = default;
public:
    struct Removal;
    using Claim = std::shared_ptr<Removal>;
    static std::shared_ptr<OwnedSaves> create(const Layout& layout, const QString& profile,
                                               const QString& local, research::DirectoryId saves,
                                               const QString& devbenchSha256);
    void requireLaunch(const QString& operation, const QString& run) const;
    void dispatched(const QString& operation) noexcept;
    bool pending() const { return launch != confirmed; }
    QString operation() const { return launch; }
    const QString& probeName() const { return probe; }
    const QString& probeMarker() const { return marker; }
    QJsonObject receipt(bool restored = false) const;
    QJsonObject candidates() const;
    std::shared_ptr<OwnedSaves> checkpoint(const QString& operation, const QJsonArray& pairs) const;
    void check() const;
    void audit() const;
    // The client acknowledges its independent copy. No output path is
    // accepted and no saved game is kept by the manager after disposal.
    static bool matchesReceipt(const QJsonObject& owned, const QJsonValue& receipt);
    void verifyProbe() const;
    Claim claim(const QJsonValue& receipt);
    void discard(const Claim& claim);
};
}
