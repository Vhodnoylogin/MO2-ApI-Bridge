#include "profile_saves.h"
#include "guarded_file.h"
#include "host_files.h"
#include <QFile>
#include <windows.h>

namespace bridge::environment {
namespace {
using namespace research;

// Pin both streams at once. A digest alone would allow replacing a source
// with a different file of the same contents during the lifetime of a lease.
struct Inputs {
    disk::ReadLock ess, skse;
    Inputs(const QString& root, const QString& first, const QString& second)
        : ess(childPath(root, first)), skse(childPath(root, second)) {
        require(!ess.missing() && !skse.missing(), "Missing save pair");
    }
};

void verifyFile(const QString& path, const FileStamp& stamp, const QString& hash) {
    require(stamp.regular && stamp.size > 0 && stamp.size <= (2LL << 30) &&
            verifiedDigest(path, stamp, QDeadlineTimer(30000)) == hash, "Save fixture size or digest mismatch");
}

// Never publish a partial pair to an active profile. Both source streams
// have already been pinned and hashed. Until commit, the only permitted
// rollback is by the exact handles returned by CREATE_NEW.
struct Pending {
    HANDLE handle = INVALID_HANDLE_VALUE;
    bool committed = false;
    Pending() = default;
    Pending(const Pending&) = delete;
    Pending& operator=(const Pending&) = delete;
    ~Pending() {
        if (handle == INVALID_HANDLE_VALUE) return;
        if (!committed) {
            FILE_DISPOSITION_INFO drop{TRUE};
            SetFileInformationByHandle(handle, FileDispositionInfo, &drop, sizeof drop);
        }
        CloseHandle(handle);
    }
    void copy(const QString& from, const QString& to, const FileStamp& stamp) {
        QFile input(from);
        require(input.open(QIODevice::ReadOnly) && input.size() == stamp.size, "Cannot read save fixture");
        handle = CreateFileW(reinterpret_cast<LPCWSTR>(("\\\\?\\" + to).utf16()), DELETE | GENERIC_WRITE,
                             FILE_SHARE_READ, nullptr, CREATE_NEW, FILE_ATTRIBUTE_NORMAL, nullptr);
        require(handle != INVALID_HANDLE_VALUE, "Cannot create private save");
        QDeadlineTimer deadline(30000);
        QByteArray buffer(256 * 1024, Qt::Uninitialized);
        for (qint64 remaining = stamp.size; remaining > 0;) {
            const auto count = DWORD(qMin<qint64>(remaining, buffer.size()));
            DWORD written = 0;
            require(!deadline.hasExpired() && input.read(buffer.data(), count) == count &&
                    WriteFile(handle, buffer.constData(), count, &written, nullptr) && count == written,
                    "Incomplete private save copy");
            remaining -= count;
        }
        const FILETIME modified{DWORD(stamp.modified), DWORD(quint64(stamp.modified) >> 32)};
        require(FlushFileBuffers(handle) && SetFileTime(handle, nullptr, nullptr, &modified),
                "Cannot finish private save");
    }
};

void checkFile(const LocalFolder& folder, const QString& name, const FileStamp& expected) {
    require(folder.stamp(name) == expected && linkCount(childPath(folder.path(), name)) == 1,
            "Save file was replaced, linked or changed");
}
}

SaveFixture SaveFixture::stage(const SaveSpec& spec, const QString& source, const QString& local, DirectoryId owned) {
    const LocalFolder from(source), to(local);
    require(from.exists() && to.id() == owned && from.id() != owned && to.entries().isEmpty(),
            "Missing source or occupied save destination");
    SaveFixture result;
    result.spec = spec;
    result.source = source;
    result.local = local;
    result.donor = from.id();
    result.owned = owned;
    result.pair = {Member{spec.stem + ".ess", spec.ess}, Member{spec.stem + ".skse", spec.skse}};
    const Inputs held(source, result.pair[0].name, result.pair[1].name);
    for (auto& member : result.pair) {
        member.original = from.stamp(member.name);
        verifyFile(childPath(source, member.name), member.original, member.digest);
    }
    std::array<Pending, 2> pending;
    for (size_t i = 0; i < result.pair.size(); ++i) {
        auto& member = result.pair[i];
        const auto path = childPath(local, member.name);
        pending[i].copy(childPath(source, member.name), path, member.original);
        member.copy = to.stamp(member.name);
        verifyFile(path, member.copy, member.digest);
    }
    result.check();
    for (auto& file : pending) file.committed = true;
    return result;
}

void SaveFixture::checkRemaining() const {
    const LocalFolder from(source), to(local);
    require(from.id() == donor, "Save source directory changed");
    int remaining = 0;
    for (const auto& member : pair) {
        checkFile(from, member.name, member.original);
        if (!member.removed) {
            checkFile(to, member.name, member.copy);
            ++remaining;
        }
    }
    // A retry after a denied directory removal must not adopt new files,
    // even when they have the expected names and identical bytes.
    require((!remaining && !to.exists()) ||
            (to.id() == owned && to.entries().size() == remaining), "Unexpected save directory contents");
}

void SaveFixture::check() const {
    for (const auto& member : pair) require(!member.removed, "Save cleanup has begun");
    checkRemaining();
}

void SaveFixture::audit() const {
    const Inputs origins(source, pair[0].name, pair[1].name), copies(local, pair[0].name, pair[1].name);
    check();
    for (const auto& member : pair) {
        verifyFile(childPath(source, member.name), member.original, member.digest);
        verifyFile(childPath(local, member.name), member.copy, member.digest);
    }
    check();
}

// A claim keeps both originals read-locked and both copies protected from
// writers. Losing either claim leaves both files alone.
struct SaveFixture::Removal {
    Inputs held;
    DirectoryId directory;
    SaveSpec spec;
    std::array<std::unique_ptr<files::Guard>, 2> copies;
    explicit Removal(const SaveFixture& fixture)
        : held(fixture.source, fixture.pair[0].name, fixture.pair[1].name),
          directory(fixture.owned), spec(fixture.spec) {}
};

SaveFixture::Claim SaveFixture::claim() const {
    auto result = std::make_shared<Removal>(*this);
    checkRemaining();
    for (size_t i = 0; i < pair.size(); ++i) {
        const auto& member = pair[i];
        verifyFile(childPath(source, member.name), member.original, member.digest);
        if (!member.removed)
            result->copies[i] = std::make_unique<files::Guard>(childPath(local, member.name), member.copy, member.digest);
    }
    checkRemaining();
    return result;
}

void SaveFixture::discard(const Claim& verified) {
    require(verified && verified->directory == owned && verified->spec == spec, "Save removal not confirmed");
    for (size_t i = 0; i < pair.size(); ++i)
        require(bool(verified->copies[i]) == !pair[i].removed, "Expired save removal claim");
    checkRemaining();
    for (size_t i = 0; i < pair.size(); ++i) {
        auto& file = verified->copies[i];
        if (!file) continue;
        file->discard();
        pair[i].removed = true;
        file.reset();
    }
    checkRemaining();
}

QJsonObject SaveFixture::receipt() const {
    return {{"saveStem", spec.stem}, {"essSha256", spec.ess}, {"skseSha256", spec.skse},
            {"sourceVerified", true}, {"copyVerified", true}, {"localDirectory", local}};
}
}
