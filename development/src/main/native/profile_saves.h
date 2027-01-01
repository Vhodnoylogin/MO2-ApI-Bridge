#pragma once
#include "environment_input.h"
#include <array>

namespace bridge::environment {
inline constexpr auto SaveFixtureSchema = "source-profile-pair/1";

// A request identifies data in the selected donor. It cannot name an
// input directory, output directory, individual extension or output file.
struct SaveSpec {
    QString stem, ess, skse;
    bool operator==(const SaveSpec&) const = default;
};

class SaveFixture final {
    struct Member {
        QString name, digest;
        research::FileStamp original{}, copy{};
        bool removed = false;
    };
    SaveSpec spec;
    QString source, local;
    research::DirectoryId donor{}, owned{};
    std::array<Member, 2> pair;
    void checkRemaining() const;
    SaveFixture() = default;
public:
    struct Removal;
    using Claim = std::shared_ptr<Removal>;

    static SaveFixture stage(const SaveSpec& spec, const QString& source, const QString& local,
                             research::DirectoryId owned);
    void check() const;
    void audit() const;
    Claim claim() const;
    void discard(const Claim& verified);
    QJsonObject receipt() const;
};
}
