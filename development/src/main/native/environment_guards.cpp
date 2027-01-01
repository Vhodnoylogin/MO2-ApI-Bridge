#include "environment_guards.h"
#include "host_files.h"
#include "owned_saves.h"
#include "text.h"
#include <QJsonArray>
#include <vector>

namespace bridge::environment {
namespace {
using namespace research;
constexpr auto MaxSaveEntries = 16384;
constexpr auto MaxSaveFile = 2LL << 30;
constexpr auto MaxSaveBytes = 512LL << 30;

bool configuration(const QString& name) {
    const auto lower = name.toLower();
    return lower != "meta.ini" && (lower.endsWith(".toml") || lower.endsWith(".ini") || lower.endsWith(".json"));
}

struct Held {
    FileStamp stamp;
    QString sha;
    std::shared_ptr<disk::ReadLock> lock;
};

struct Budget {
    QDeadlineTimer deadline{80000};
    int entries = 0;
    qint64 bytes = 0;
};

QJsonArray identity(DirectoryId id) { return {qint64(id.volume), QString::number(id.file)}; }

// Keep only file identity, content digest and read handles between scans.
// Membership checks use a fresh walk. While the handles exclude writers
// a repeat readiness check can reuse digests. Return hashes every file again.
struct Tree {
    QString label, path;
    bool configs;
    QHash<QString, Held> files;
    QJsonObject baseline;

    void visit(const LocalFolder& folder, const QString& prefix, int depth, Budget& budget,
               bool initial, bool finalRead, QJsonObject& records, qint64& bytes, int& directories) {
        require(depth <= 128 && folder.exists() && !budget.deadline.hasExpired(),
                "Original directory unavailable or verification timed out");
        if (!configs || !depth) records.insert(prefix, identity(folder.id()));
        QSet<QString> names;
        for (const auto& entry : folder.entries()) {
            if (configs && !entry.directory && !configuration(entry.name)) continue;
            const auto name = folded(entry.name);
            require(!entry.redirected && validPart(entry.name) && !names.contains(name),
                    "Redirected or ambiguous original input");
            names.insert(name);
            require(++budget.entries <= (configs ? 1000000 : MaxSaveEntries) && !budget.deadline.hasExpired(),
                    "Too many original inputs or verification timed out");
            const auto relative = prefix + entry.name;
            if (entry.directory) {
                ++directories;
                visit(folder.child(entry.name), relative + '/', depth + 1, budget, initial, finalRead,
                      records, bytes, directories);
                continue;
            }
            const auto file = childPath(folder.path(), entry.name);
            if (initial) {
                auto lock = std::make_shared<disk::ReadLock>(folder, entry.name);
                require(!lock->missing(), "Original file disappeared");
                const auto stamp = folder.stamp(entry.name);
                require(stamp.regular && stamp.size >= 0 && stamp.size <= (configs ? 256LL << 20 : MaxSaveFile) &&
                        stamp.size <= MaxSaveBytes - budget.bytes, "Original file outside inspection budget");
                files.insert(relative, Held{stamp, verifiedDigest(file, stamp, budget.deadline), std::move(lock)});
            }
            const auto it = files.constFind(relative);
            require(it != files.cend() && it->stamp == folder.stamp(entry.name) && linkCount(file) == 1,
                    "Unexpected or replaced original file");
            if (finalRead)
                require(verifiedDigest(file, it->stamp, budget.deadline) == it->sha, "Original bytes changed");
            const auto& stamp = it->stamp;
            bytes += stamp.size;
            budget.bytes += stamp.size;
            records.insert(relative, QJsonArray{identity(stamp.id), stamp.size, QString::number(stamp.created),
                                               QString::number(stamp.modified), it->sha});
        }
    }

    void inspect(Budget& budget, bool initial, bool finalRead) {
        const LocalFolder folder(path);
        require(!configs || folder.exists(), "Source mod unavailable for configuration protection");
        QJsonObject records;
        qint64 bytes = 0;
        int directories = 0;
        if (folder.exists()) visit(folder, {}, 0, budget, initial, finalRead, records, bytes, directories);
        QJsonObject row{{"state", folder.exists() ? "directory" : "absent"}, {"files", files.size()},
                        {"bytes", bytes}, {"sha256", digest(records)}};
        if (!configs) row.insert("directories", directories);
        if (initial) baseline = row;
        else require(row == baseline, configs ? "Source configuration membership changed" :
                                                "Original saves changed during the lease");
    }
};
}

struct OriginalInputs::State {
    QString alias, source;
    QStringList activeNames;
    bool configs = false;
    std::vector<Tree> trees;
    QJsonObject configProof, saveProof;

    void scan(bool initial, bool finalRead) {
        if (configs) require(activeMods(readFile(source)) == activeNames, "Source mod selection changed");
        Budget saveBudget, configBudget;
        for (auto& tree : trees) tree.inspect(tree.configs ? configBudget : saveBudget, initial, finalRead);
    }
};

OriginalInputs::OriginalInputs(const Layout& layout, const Lease& lease, bool configs, const QString& documents)
    : state(std::make_unique<State>()) {
    auto& s = *state;
    s.configs = configs;
    const auto donor = profilePath(layout, lease.source);
    if (configs) {
        s.source = join(donor, "modlist.txt");
        s.activeNames = activeMods(readFile(s.source));
        for (const auto& name : s.activeNames) s.trees.push_back({name, join(layout.mods, name), true});
    }
    if (!documents.isEmpty()) {
        const auto game = join(documents, lease.vr() ? "My Games/Skyrim VR" : "My Games/Skyrim Special Edition");
        s.alias = join(game, "__MO_Saves");
        s.trees.push_back({"source-profile", join(donor, "saves"), false});
        if (layout.profile != lease.source)
            s.trees.push_back({"original-profile", join(profilePath(layout, layout.profile), "saves"), false});
        s.trees.push_back({"documents-saves", join(game, "Saves"), false});
        s.trees.push_back({"documents-mo2-alias", s.alias, false});
    }
    s.scan(true, false);
    s.scan(false, false);
    qint64 bytes = 0;
    qsizetype files = 0;
    QJsonObject mods, roots;
    for (const auto& tree : s.trees) {
        if (tree.configs) {
            mods.insert(tree.label, tree.baseline);
            bytes += tree.baseline.value("bytes").toInteger();
            files += tree.files.size();
        } else roots.insert(tree.label, tree.baseline);
    }
    if (configs)
        s.configProof = {{"files", files}, {"bytes", bytes}, {"sha256", digest(mods)}, {"verified", true}};
    if (!roots.isEmpty()) s.saveProof = {{"roots", roots}, {"sha256", digest(roots)}, {"verified", true}};
}

OriginalInputs::~OriginalInputs() = default;

void OriginalInputs::checkProbe(const OwnedSaves& owned) const {
    require(!state->alias.isEmpty(), "No physical save alias bound to this lease");
    owned.verifyProbe();
    require(disk::ReadLock(join(state->alias, owned.probeName())).missing(),
            "The mapping probe exists in the physical save alias");
}

void OriginalInputs::verify(const OwnedSaves* owned, bool finalRead) const {
    state->scan(false, finalRead);
    if (owned && !state->alias.isEmpty()) checkProbe(*owned);
}

void OriginalInputs::describe(QJsonObject& evidence, bool restored, bool mapping) const {
    if (state->configs) {
        auto proof = state->configProof;
        proof.insert("protectionActive", !restored);
        evidence.insert("configProtection", proof);
    }
    if (!state->alias.isEmpty()) {
        auto proof = state->saveProof;
        if (mapping) proof.insert("physicalProbeAbsent", true);
        evidence.insert("originalSaves", proof);
    }
}

void OriginalInputs::release() { state->trees.clear(); }
}
