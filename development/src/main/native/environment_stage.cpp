#include "environment_stage.h"
#include "guarded_file.h"
#include "host_files.h"
#include "text.h"
#include <QDir>
#include <QUuid>

namespace bridge::environment {
namespace {
using namespace research;
std::optional<DirectoryId> identify(const LocalFolder& folder) {
    if (!folder.exists()) return {};
    return folder.id();
}

// DevBench writes its settings back on startup. Only keys absent in the
// input may acquire these defaults. Never coerce types or drop other keys.
bool devBenchWrite(const QByteArray& source, const QByteArray& observed) {
    if (!observed.isValidUtf8()) return false;
    auto expected = parseObject(source);
    const auto actual = parseObject(observed);
    const QJsonObject defaults{{"disableVanityCamera", true}, {"allowMemoryWrites", false},
                               {"autoDismissMenus", QJsonArray{}}, {"allowedOrigins", QJsonArray{}}};
    for (auto it = defaults.begin(); it != defaults.end(); ++it)
        if (!expected.contains(it.key()) && actual.contains(it.key())) expected.insert(it.key(), it.value());
    return actual == expected;
}
}

struct StagedPlugins::Transfer {
    LocalFolder parent;
    std::vector<std::unique_ptr<disk::ReadLock>> inputs;
    std::vector<std::unique_ptr<files::PendingFile>> outputs;
    explicit Transfer(LocalFolder where) : parent(std::move(where)) {}
};

StagedPlugins::StagedPlugins(const Layout& host, const Registry& registry, const QJsonArray& requested, qint64 budget)
    : root(host.overwrite) {
    // Validate the destination before any directory creation. Resolving an
    // unsafe manager layout later in the root audit would already be too late.
    for (const auto& other : {host.game, host.profiles, host.mods, host.plugins})
        require(key(root) != key(other) && !below(root, other) && !below(other, root),
                "Overwrite overlaps another manager or game directory");
    const LocalFolder base(root);
    id = base.id();
    for (const auto& other : {host.game, host.profiles, host.mods, host.plugins})
        require(LocalFolder(other).id() != id, "Overwrite aliases a protected root");
    auto dir = base;
    auto descend = [&](const QString& leaf) {
        dir = dir.child(leaf);
        const auto before = identify(dir);
        folders.push_back({dir.path(), before, before});
    };
    descend("SKSE");
    descend("Plugins");
    QSet<QString> used;
    for (const auto& value : requested) {
        const auto row = value.toObject();
        Item item;
        item.resource = registry.find("stagedPlugin", row.value("resourceId").toString(), row.value("sha256").toString());
        const auto& name = item.resource.destination;
        require(Resource::pluginDestination(name) && row.value("destination") == name && !used.contains(folded(name)),
                "Plugin destination differs from its registration or is ambiguous");
        used.insert(folded(name));
        item.destination = join(root, name);
        const bool config = name == DevBenchConfig;
        if (config) {
            descend("devbench");
            backup = registry.devBenchBackup();
            require(disk::ReadLock(backup).missing(), "Previous DevBench configuration needs recovery");
        }
        QByteArray prepared;
        item.source = item.resource.verify(config ? &prepared : nullptr);
        const disk::ReadLock prior(item.destination);
        if (item.resource.beforeSha256.isEmpty()) {
            require(prior.missing(), "Existing Overwrite plugin must not be replaced");
        } else {
            require(config && !prior.missing(), "Expected the pinned DevBench configuration");
            item.original = files::stamp(item.destination);
            require(item.original.id != item.source.id && item.original.size <= MaxConfigBytes,
                    "Expected an independent DevBench configuration");
            const auto raw = readFile(item.destination, MaxConfigBytes);
            require(raw.isValidUtf8() && sha256(raw) == item.resource.beforeSha256,
                    "Original DevBench configuration differs from its registration");
            auto original = parseObject(raw);
            original.insert("alwaysActive", true);
            require(original == parseObject(prepared), "Only DevBench alwaysActive may change");
        }
        require(item.source.size <= budget, "Plugin set exceeds the VFS byte budget");
        budget -= item.source.size;
        items.push_back(std::move(item));
    }
    require(!items.empty(), "No plugins to stage");
}

QJsonArray StagedPlugins::paths() const {
    QJsonArray result;
    for (const auto& item : items) result.append(item.resource.destination);
    return result;
}

void StagedPlugins::pin(QJsonArray& pins, int capacity) const {
    QMap<QString, QJsonObject> byPath;
    for (const auto& pin : pins) {
        const auto row = pin.toObject();
        byPath.insert(folded(row.value("path").toString()), row);
    }
    for (const auto& item : items) {
        const auto& name = item.resource.destination;
        const auto prior = byPath.value(folded(name));
        if (prior.isEmpty()) {
            pins.append(QJsonObject{{"path", name}, {"real", key(item.destination)}, {"sha256", item.resource.sha256}});
        } else require(prior.value("real") == key(item.destination) && prior.value("sha256") == item.resource.sha256,
                       "The plugin conflicts with a requested VFS pin or a virtual VR exclusion");
    }
    require(pins.size() <= capacity, "Combined VFS paths exceed the configured limit");
}

LocalFolder StagedPlugins::directory() const {
    auto dir = LocalFolder(root);
    require(dir.id() == id, "Overwrite directory was replaced");
    for (const auto& folder : folders) {
        dir = dir.child(folder.path.section('\\', -1));
        require(identify(dir) == folder.current, "Plugin directory was replaced");
    }
    return dir;
}

// Worker. Hold the source files and the target ancestry through publication.
// Temporary names cannot be discovered as SKSE DLLs during the copy.
void StagedPlugins::prepare() {
    require(!published && !transfer, "Plugin transfer already started");
    (void)directory();
    LocalFolder parent(root);
    require(parent.id() == id, "Overwrite changed before staging");
    for (auto& folder : folders) {
        const auto name = folder.path.section('\\', -1);
        const bool create = !folder.current;
        if (create) require(QDir(parent.path()).mkdir(name), "Cannot reserve an Overwrite directory");
        parent = parent.child(name);
        if (create) folder.current = parent.id();
        require(parent.id() == folder.current, "Plugin directory changed during staging");
    }
    transfer = std::make_shared<Transfer>(parent);
    for (auto& item : items) {
        const auto& src = item.resource.source;
        auto& lock = transfer->inputs.emplace_back(std::make_unique<disk::ReadLock>(src));
        require(!lock->missing() && files::stamp(src) == item.source, "Staging source changed");
        if (item.resource.beforeSha256.isEmpty())
            require(disk::ReadLock(item.destination).missing(), "Overwrite plugin appeared during staging");
        item.temporary = childPath(item.destination.section('\\', 0, -2),
                                   ".bridge-transfer-" + QUuid::createUuid().toString(QUuid::Id128));
        auto& file = transfer->outputs.emplace_back(std::make_unique<files::PendingFile>());
        file->copy(src, item.temporary, item.source);
        item.copy = files::stamp(item.temporary);
        require(item.copy.id != item.source.id && item.copy.size == item.source.size &&
                verifiedDigest(item.temporary, item.copy, QDeadlineTimer(30000)) == item.resource.sha256,
                "New plugin copy does not match its registered digest");
    }
    // Only the exact registered DevBench JSON can be occupied. Keep its
    // original NTFS object locked outside the VFS until rollback or restore.
    for (auto& item : items) {
        if (item.resource.beforeSha256.isEmpty()) continue;
        auto guard = std::make_unique<files::Guard>(item.destination, item.original, item.resource.beforeSha256);
        guard->moveTo(backup);
        item.retained = std::move(guard);
    }
}

// Qt. The caller has rechecked the mutation, profile and session. No
// replace flag is used. A collision on a later item rolls back the earlier
// renames by their original handles before the test profile is selected.
void StagedPlugins::publish() {
    require(transfer && transfer->outputs.size() == items.size() && !published, "No prepared plugin transfer");
    for (size_t i = 0; i < items.size(); ++i) {
        const auto& item = items[i];
        transfer->outputs[i]->publish(item.destination);
        require(files::stamp(item.destination) == item.copy, "Published plugin changed");
    }
    for (auto& file : transfer->outputs) file->commit();
    published = true;
    transfer.reset();
}

// Re-establish the registered byte pin before a checkpoint or relaunch.
// The original Overwrite object stays locked throughout. A change outside
// the lifetime of the observed game, or a replacement, requires recovery.
void StagedPlugins::returnDevBench(qint64 gameStart, qint64 gameExit) {
    if (!hasDevBench()) return;
    const auto dir = directory();
    for (auto& item : items) {
        if (item.resource.destination != DevBenchConfig) continue;
        QByteArray prepared, actual;
        require(published && !item.removed && item.resource.verify(&prepared) == item.source,
                "DevBench registration source changed");
        const auto current = files::stamp(item.destination);
        require(current.regular && current.id == item.copy.id && current.created == item.copy.created &&
                current.size > 0 && current.size <= MaxConfigBytes, "DevBench settings were replaced");
        const auto digest = verifiedDigest(item.destination, current, QDeadlineTimer(30000), &actual);
        if (current == item.copy && digest == item.resource.sha256) return;
        require(gameStart > 0 && current.modified >= gameStart && current.modified <= gameExit &&
                devBenchWrite(prepared, actual), "Unrecognized change to staged DevBench settings");
        auto id = current.id;
        if (actual != prepared) {
            files::Guard changed(item.destination, current, digest);
            id = changed.replace(prepared);
        }
        const disk::ReadLock held(item.destination);
        const auto next = files::stamp(item.destination);
        require(!held.missing() && next.id == id && next.size == prepared.size() &&
                verifiedDigest(item.destination, next, QDeadlineTimer(30000)) == item.resource.sha256,
                "Cannot restore the registered DevBench bytes");
        item.copy = next;
        item.rewriteSha256 = digest;
    }
}

void StagedPlugins::checkIdentities() const {
    const auto dir = directory();
    require(published, "No published plugins");
    for (const auto& item : items) {
        const disk::ReadLock source(item.resource.source), copy(item.destination);
        require(!item.removed && !source.missing() && !copy.missing() &&
                files::stamp(item.resource.source) == item.source && files::stamp(item.destination) == item.copy,
                "A plugin changed during VFS verification");
    }
}

void StagedPlugins::audit() const {
    require(published, "Plugins were not published");
    const auto dir = directory();
    for (const auto& item : items) {
        require(!item.removed && item.resource.verify() == item.source, "Plugin source changed");
        const disk::ReadLock held(item.destination);
        require(!held.missing() && files::stamp(item.destination) == item.copy &&
                verifiedDigest(item.destination, item.copy, QDeadlineTimer(30000)) == item.resource.sha256,
                "Staged plugin changed");
    }
}

void StagedPlugins::Item::verifyOriginal() const {
    const disk::ReadLock held(destination);
    if (resource.beforeSha256.isEmpty() || retained) {
        require(held.missing(), "Replacement appeared during recovery");
    } else {
        require(!held.missing() && files::stamp(destination) == original &&
                verifiedDigest(destination, original, QDeadlineTimer(30000)) == resource.beforeSha256,
                "Original DevBench configuration was not restored");
    }
}

// Worker. Acquire every remaining copy before removing any of them. A
// retry may only finish this same set. Never adopt a late replacement.
void StagedPlugins::discard() {
    transfer.reset();
    {
        const auto dir = directory();
        std::vector<std::pair<Item*, std::unique_ptr<files::Guard>>> claims;
        for (auto& item : items) {
            if (!item.temporary.isEmpty())
                require(disk::ReadLock(item.temporary).missing(), "Temporary plugin file still present");
            if (!published) continue;
            if (item.removed) {
                item.verifyOriginal();
            } else {
                claims.emplace_back(&item, std::make_unique<files::Guard>(item.destination, item.copy, item.resource.sha256));
            }
        }
        for (auto& [item, claim] : claims) {
            claim->discard();
            item->removed = true;
        }
        for (auto& item : items) {
            if (!item.retained) continue;
            item.retained->moveTo(item.destination);
            item.retained.reset();
        }
    }
    for (auto it = folders.rbegin(); it != folders.rend(); ++it) {
        if (it->current && !it->prior) {
            files::discardEmpty(it->path, *it->current);
            it->current.reset();
        }
    }
    verifyReturn();
}

void StagedPlugins::verifyReturn() const {
    const auto dir = directory();
    for (const auto& folder : folders)
        require(folder.current == folder.prior, "An owned plugin directory is still present");
    for (const auto& item : items) {
        require(!item.retained && (!published || item.removed), "Plugin return not established");
        if (published || !item.resource.beforeSha256.isEmpty()) item.verifyOriginal();
    }
}

QJsonArray StagedPlugins::receipt(bool restored) const {
    require(published, "No published plugin evidence");
    QJsonArray result;
    for (const auto& item : items) {
        auto row = item.resource.describe();
        row.remove("kind");
        if (!item.rewriteSha256.isEmpty()) row.insert("devBenchRewriteSha256", item.rewriteSha256);
        require(item.removed == restored, "Inconsistent plugin evidence");
        if (restored) {
            row.insert("removed", true);
            row.insert("vfsRestored", true);
        } else {
            row.insert("sourceVerified", true);
            row.insert("copyVerified", true);
            row.insert("vfsVerified", true);
        }
        result.append(row);
    }
    return result;
}
}
