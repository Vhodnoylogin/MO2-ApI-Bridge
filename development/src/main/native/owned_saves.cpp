#include "owned_saves.h"
#include "guarded_file.h"
#include "host_files.h"
#include "text.h"
#include <QDir>
#include <QFile>
#include <QRegularExpression>
#include <QThread>
#include <QUuid>
#include <vector>

namespace bridge::environment {
namespace {
using namespace research;
constexpr auto MaxFileSize = 256 << 20;

QJsonValue valueOrNull(const QString& value) {
    return value.isEmpty() ? QJsonValue::Null : QJsonValue(value);
}
QStringList list(const LocalFolder& folder) {
    QStringList names;
    for (const auto& item : folder.entries()) {
        require(!item.directory && !item.redirected && validPart(item.name), "Unexpected save directory entry");
        names.append(item.name);
    }
    names.sort();
    return names;
}
void header(const QString& path, bool ess) {
    const QByteArray expected = ess ? "TESV_SAVEGAME" : "SKSE";
    QFile file(path);
    require(file.open(QIODevice::ReadOnly) && file.read(expected.size()) == expected, "Invalid save or cosave header");
}
}

std::shared_ptr<OwnedSaves> OwnedSaves::create(const Layout& layout, const QString& profile,
                                               const QString& local, DirectoryId saves, const QString& devbenchSha256) {
    auto result = std::shared_ptr<OwnedSaves>(new OwnedSaves);
    const LocalFolder target(local);
    require(profile.startsWith("Autotest-") && target.id() == saves && target.entries().isEmpty() &&
            join(profilePath(layout, profile), "saves") == local, "Expected private empty saves");
    result->local = local;
    result->owned = saves;
    result->testRun = profile.mid(9);
    result->devbench = devbenchSha256;
    result->marker = QUuid::createUuid().toString(QUuid::Id128);
    result->nonce = QUuid::createUuid().toString(QUuid::Id128);
    result->probe = "Autotest_Map_" + result->marker + ".probe";
    files::PendingFile file;
    const auto bytes = result->nonce.toLatin1();
    file.write(childPath(local, result->probe), bytes);
    result->accepted.files.insert(result->probe, {target.stamp(result->probe), sha256(bytes)});
    require(list(target) == result->accepted.files.keys(), "Private saves changed during probe creation");
    file.commit();
    return result;
}

void OwnedSaves::requireLaunch(const QString& operation, const QString& run) const {
    require(!pending() && run == testRun && !operation.isEmpty() && launch != operation &&
            removed.isEmpty(), "A new owned launch needs a matching run, fresh operation and confirmed saves");
}
void OwnedSaves::dispatched(const QString& operation) noexcept { launch = operation; }

OwnedSaves::Snapshot OwnedSaves::observe() const {
    const LocalFolder folder(local);
    require(folder.id() == owned, "Private save directory changed");
    const auto names = list(folder);
    require(names.contains(probe) && names.size() <= 1 + 2 * MaxOwnedPairs, "Missing probe or too many owned saves");
    const auto prefix = "Autotest_" + QString(testRun).replace('-', '_') + '_';
    static const QRegularExpression valid(R"(\A[A-Za-z0-9_-]{1,160}\z)");
    std::vector<std::unique_ptr<disk::ReadLock>> locks;
    Snapshot result;
    QMap<QString, QJsonObject> pairs;
    QSet<QString> spellings;
    const QDeadlineTimer deadline(30000);
    for (const auto& name : names) {
        const auto path = childPath(local, name);
        auto& hold = locks.emplace_back(std::make_unique<disk::ReadLock>(path));
        require(!hold->missing(), "Save file is no longer present");
        const auto stamp = folder.stamp(name);
        require(stamp.regular && stamp.size > 0 && stamp.size <= MaxFileSize, "Invalid owned save size");
        if (name == probe) {
            require(stamp.size == 32, "Invalid probe length");
            result.files.insert(name, {stamp, verifiedDigest(path, stamp, deadline)});
            continue;
        }
        const auto stem = name.section('.', 0, -2);
        const auto ext = name.section('.', -1).toLower();
        require((ext == "ess" || ext == "skse") && valid.match(stem).hasMatch() &&
                stem.startsWith(prefix) && stem.size() > prefix.size() && !spellings.contains(name.toLower()),
                "Unrecognized or ambiguous owned save name");
        spellings.insert(name.toLower());
        header(path, ext == "ess");
        const auto hash = verifiedDigest(path, stamp, deadline);
        result.files.insert(name, {stamp, hash});
        auto& row = pairs[stem];
        row.insert("saveStem", stem);
        row.insert(ext + "Sha256", hash);
        row.insert(ext + "Bytes", stamp.size);
    }
    require(names == list(folder), "Save membership changed during inspection");
    for (auto it = accepted.files.cbegin(); it != accepted.files.cend(); ++it)
        require(result.files.contains(it.key()) && result.files[it.key()] == it.value(),
                "The mapping probe or a confirmed save changed");
    for (const auto& row : pairs) {
        require(row.size() == 5, "Incomplete save pair");
        result.pairs.append(row);
    }
    return result;
}

OwnedSaves::Snapshot OwnedSaves::stable() const {
    // Release the first read locks so that a writer can finish. This is
    // an observation at two instants, not evidence of a game save event.
    const auto first = observe();
    QThread::msleep(150);
    require(first == observe(), "Private saves changed during inspection");
    return first;
}

QJsonObject OwnedSaves::receipt(bool restored) const {
    const QJsonObject mapping{{"marker", marker}, {"nonce", nonce}, {"sha256", accepted.files.value(probe).digest},
                              {"preparedBeforeLaunch", true}};
    QJsonObject row{{"localDirectory", local}, {"mode", "devbench-files"}, {"devbenchSha256", devbench},
                    {"mapping", mapping}, {"probeVerified", true}, {"pairs", accepted.pairs},
                    {"launchOperationId", valueOrNull(launch)}, {"checkpointLaunchOperationId", valueOrNull(confirmed)}};
    if (restored) {
        require(!pending() && removed.size() == accepted.files.size(),
                "Save return not verified");
        row.insert("clientReceiptAccepted", !accepted.pairs.isEmpty());
    }
    return row;
}

QJsonObject OwnedSaves::candidates() const {
    require(pending(), "No pending save observation");
    auto result = receipt();
    result.insert("complete", false);
    result.insert("candidates", QJsonArray{});
    try {
        const auto found = stable();
        result.insert("candidates", found.pairs);
        result.insert("complete", true);
    } catch (const std::exception&) {
        result.insert("probeVerified", false);
        result.insert("reason", "incompleteSaveObservation");
    }
    return result;
}

std::shared_ptr<OwnedSaves> OwnedSaves::checkpoint(const QString& operation, const QJsonArray& pairs) const {
    require(pending() && launch == operation, "Expected the last pending launch operation");
    auto next = std::make_shared<OwnedSaves>(*this);
    const auto snapshot = stable();
    require(snapshot.pairs == pairs, "Save checkpoint differs from the confirmed file list");
    next->accepted = snapshot;
    next->confirmed = operation;
    return next;
}

void OwnedSaves::check() const {
    require(!pending() && removed.isEmpty(), "Owned saves need confirmation or recovery");
    const LocalFolder folder(local);
    require(folder.id() == owned && list(folder) == accepted.files.keys(), "The set of private saves changed");
    for (auto it = accepted.files.cbegin(); it != accepted.files.cend(); ++it)
        require(folder.stamp(it.key()) == it->stamp && linkCount(childPath(local, it.key())) == 1,
                "The probe or a save changed");
}
void OwnedSaves::audit() const {
    check();
    require(observe() == accepted, "Unexpected private save activity");
}

bool OwnedSaves::matchesReceipt(const QJsonObject& owned, const QJsonValue& receipt) {
    const auto pairs = owned.value("pairs").toArray();
    if (pairs.isEmpty()) return receipt.isUndefined();
    const auto checkpoint = owned.value("checkpointLaunchOperationId").toString();
    return !checkpoint.isEmpty() && checkpoint == owned.value("launchOperationId").toString() &&
           receipt == QJsonValue(QJsonObject{{"checkpointLaunchOperationId", checkpoint}, {"pairs", pairs}});
}

void OwnedSaves::verifyProbe() const {
    const LocalFolder folder(local);
    const auto path = childPath(local, probe);
    disk::ReadLock lock(path);
    const auto original = accepted.files.value(probe);
    require(folder.id() == owned && !lock.missing() && folder.stamp(probe) == original.stamp &&
            verifiedDigest(path, original.stamp, QDeadlineTimer(5000)) == original.digest,
            "Private mapping probe changed");
}

// Claim exactly the verified files by identity. A client receipt is never
// permission to remove a later replacement, a new pair or an unknown file.
struct OwnedSaves::Removal {
    const OwnedSaves* source;
    std::vector<std::pair<QString, std::unique_ptr<files::Guard>>> copies;
};

void OwnedSaves::remaining() const {
    const LocalFolder folder(local);
    if (!folder.exists() && removed.size() == accepted.files.size()) return;
    require(folder.id() == owned, "Private save directory was replaced");
    QStringList names;
    for (auto it = accepted.files.cbegin(); it != accepted.files.cend(); ++it) {
        if (removed.contains(it.key())) continue;
        require(folder.stamp(it.key()) == it->stamp, "Unclaimed save replacement");
        names.append(it.key());
    }
    require(list(folder) == names, "Unconfirmed entries in private save directory");
}

OwnedSaves::Claim OwnedSaves::claim(const QJsonValue& client) {
    require(!pending(), "Save checkpoint required before restoration");
    require(matchesReceipt(receipt(), client), "Save handoff does not match the latest checkpoint");
    remaining();
    auto result = std::make_shared<Removal>();
    result->source = this;
    for (auto it = accepted.files.cbegin(); it != accepted.files.cend(); ++it) {
        if (!removed.contains(it.key()))
            result->copies.emplace_back(it.key(), std::make_unique<files::Guard>(
                childPath(local, it.key()), it->stamp, it->digest));
    }
    remaining();
    return result;
}

void OwnedSaves::discard(const Claim& claim) {
    require(claim && claim->source == this && claim->copies.size() + removed.size() == accepted.files.size(),
            "Missing or expired owned-save claim");
    remaining();
    for (auto& [name, file] : claim->copies) {
        file->discard();
        removed.insert(name);
        file.reset();
    }
    remaining();
}
}
