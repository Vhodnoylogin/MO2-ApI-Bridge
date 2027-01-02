#include "files.h"
#include <algorithm>

namespace vortex {
namespace {
using namespace research::compat;
struct Candidate {
    QString mod;
    const Tree* tree;
    const Entry* entry;
    bool overridden;
};
struct Row {
    QString path;
    const Tree* target = nullptr;
    const Entry* deployed = nullptr;
    QList<Candidate> sources;
    QString expected, source, problem;
    qint64 time = -1;
    bool declared = false;
};
struct Output {
    Inventory inventory;
    Projection projection{};
    QHash<QString,qsizetype> layers;
    QJsonObject counts;
    QJsonArray files, issues;
    bool complete = true;

    void gap(const QString& reason, const QString& subject) {
        complete = false;
        issues.append(QJsonObject{{"reason",reason},{"subject",subject}});
    }
    void expose(const QString& path, const Row& row, const QString& owner) {
        const auto& file = *row.deployed;
        const auto id = path.left(5) + owner;
        if (!layers.contains(id)) {
            const auto pos = inventory.sources.size();
            layers.insert(id,pos);
            projection.layers.append(pos);
            inventory.sources.append({owner.isEmpty() ? "physical" : "mod",
                owner.isEmpty() ? QString{} : owner, row.target->path, row.target->identity, {}});
        }
        auto& layer = inventory.sources[layers.value(id)];
        layer.files.append({path,file.relative,file.stamp.size,unixNanoseconds(file.stamp.modified)});
    }
};

QString pathOf(const QString& prefix, const QString& path) {
    return prefix + folded(path);
}

class Deployment {
    const QJsonObject& input;
    const QString root, staging;
    Rules rules;
    Evidence evidence;
    QMap<QString,Row> rows;
    QHash<QString,QString> prefixes;
    QSet<QString> targets;
    QSet<QString> declaredTypes;
    Output out;
    void destination(const QJsonObject& target);
    void candidates(const Mod& mod);
    void resolve(const QString& key, const Row& row);
public:
    explicit Deployment(const QJsonObject& data)
        : input(data), root(localPath(required(data,"root"))), staging(localPath(required(data,"staging"))),
          rules(array(data,"mods")) {}
    QJsonObject report();
};

void Deployment::destination(const QJsonObject& target) {
    const auto type = target.value("type").toString();
    check(target.value("type").isString() && !declaredTypes.contains(type), "Ambiguous mod type");
    declaredTypes.insert(type);
    if (target.value("path").isNull()) { out.gap("unsupportedTarget", type); return; }
    const auto folder = localPath(required(target,"path"));
    const bool gameRoot = folded(folder) == folded(root);
    check(gameRoot || folded(folder) == folded(childPath(root,"Data")), "Invalid deployment destination");
    const QString prefix = gameRoot ? "Root/" : "Data/";
    prefixes.insert(type,prefix);
    if (!targets.contains(prefix)) {
        targets.insert(prefix);
        const auto& physical = evidence.read(folder,gameRoot);
        check(physical.exists, "Deployment directory missing");
        for (auto it=physical.files.cbegin(); it!=physical.files.cend(); ++it) {
            if (it.key().section('/',-1) == "__folder_managed_by_vortex") continue;
            if (it.key().startsWith("vortex.deployment.") && !it.key().contains('/') &&
                it.key().endsWith(".json")) continue;
            auto& row = rows[prefix + it.key()];
            row.target = &physical;
            row.path = it->relative;
            row.deployed = &it.value();
        }
    }
    const auto manifest = target.value("manifest").toObject();
    const auto entries = array(manifest,"files");
    const bool bound = manifest.value("instance") == input.value("instance") &&
        manifest.value("gameId") == input.value("game") && flag(manifest,"sameTarget") &&
        manifest.value("deploymentMethod").isString() && manifest.value("deploymentMethod") == input.value("method");
    if (!bound && !entries.isEmpty()) out.gap("unboundManifest", type);
    for (const auto& value : entries) {
        const auto item = value.toObject();
        const auto rel = relative(required(item,"path"));
        auto& row = rows[pathOf(prefix,rel)];
        if (row.path.isEmpty()) row.path = rel;
        if (row.declared) { row.problem = "ambiguousManifest"; continue; }
        row.declared = true;
        row.source = item.value("source").toString();
        row.expected = rules.byFolder.value(folded(row.source));
        row.time = item.value("time").toInteger(-1);
        if (!bound) row.problem = "unboundManifest";
        else if (flag(item,"merged")) row.problem = "merged";
        else if (flag(item,"redirected")) row.problem = "redirected";
        else if (row.expected.isEmpty() || rules.mods.value(row.expected).type != type) row.problem = "unknownSource";
    }
}

void Deployment::candidates(const Mod& mod) {
    if (!prefixes.contains(mod.type)) { out.gap("unknownModType",mod.id); return; }
    const auto& folder = evidence.read(childPath(staging,mod.source));
    if (!folder.exists) { out.gap("missingStagingFolder",mod.id); return; }
    const auto prefix = prefixes.value(mod.type);
    for (auto it=folder.files.cbegin(); it!=folder.files.cend(); ++it) {
        auto& row = rows[prefix + it.key()];
        if (row.path.isEmpty()) row.path = it->relative;
        row.sources.append({mod.id,&folder,&it.value(),mod.overrides.contains(it.key())});
    }
}

void Deployment::resolve(const QString& key, const Row& row) {
    QStringList active;
    QJsonArray sources;
    const auto file = row.deployed;
    const auto digest = file && (row.declared || !row.sources.isEmpty()) ? evidence.hash(*row.target,*file) : QString();
    bool linked = false, matched = false, eligible = false, found = false;
    for (const auto& source : row.sources) {
        const auto& mod = *rules.mods.constFind(source.mod);
        const bool on = mod.enabled && !source.overridden;
        if (on) active << source.mod;
        const auto hash = evidence.hash(*source.tree,*source.entry);
        const bool same = file && file->stamp.id == source.entry->stamp.id;
        if (source.mod == row.expected) {
            found = true;
            eligible = on;
            matched = file && hash == digest;
            linked = same;
        }
        sources.append(QJsonObject{{"id",source.mod},{"enabled",mod.enabled},{"overridden",source.overridden},
            {"sha256",hash},{"sameFile",same},{"sameContent",file && hash == digest}});
    }
    const auto prediction = rules.prediction(active);
    const auto predicted = prediction.value("winner").toString();
    // Vortex 2.9.1 LinkingDeployment writes the directory walker's
    // integer seconds times 1000. Also accept exact millisecond manifests.
    const auto deployedMs = file ? unixNanoseconds(file->stamp.modified) / 1000000 : -1;
    const bool timeMatches = row.time >= 0 && deployedMs >= 0 &&
        (row.time == deployedMs || row.time == (deployedMs / 1000) * 1000);
    QString status = row.problem;
    if (status.isEmpty()) {
        if (!row.declared) {
            if (!active.isEmpty()) status = "undeclared";
            else status = file ? "unmanaged" : "inactive";
        } else if (!file) status = "missing";
        else if (!found) status = "missingSource";
        else if (!eligible) status = "inactiveSource";
        else if (!matched) status = "modified";
        else if (input.value("method") != "hardlink_activator") status = "unsupportedMethod";
        else if (!linked) status = "detached";
        else if (!timeMatches)
            status = "timestampChanged";
        else if (input.value("pending") != false) status = "pending";
        else if (!predicted.isEmpty() && predicted != row.expected) status = "ruleMismatch";
        else if (prediction.value("state") == "cycle") status = "ruleCycle";
        else status = "verified";
    }
    const bool verified = status == "verified";
    if (!verified && status != "unmanaged" && status != "inactive") out.complete = false;
    increment(out.counts,status);
    const auto path = key.left(5) + row.path;
    QJsonObject result{{"path",path},{"status",status},{"winner",verified ? QJsonValue(row.expected) : QJsonValue()},
        {"manifestMod",nullable(row.expected)},{"manifestSource",nullable(row.source)},
        {"prediction",prediction},{"deployed",bool(file)},{"sha256",nullable(digest)},{"sources",sources}};
    if (file) {
        result.insert("bytes",file->stamp.size);
        out.expose(key,row,verified ? row.expected : QString{});
    }
    out.files.append(result);
}

// Native masters have fixed positions independently of the explicit Vortex list.
QJsonObject pluginRecord(const QJsonObject& input, const QMap<QString,Row>& files, Output& out) {
    const auto profile = required(input,"profile");
    QStringList primary{"skyrim.esm","update.esm","dawnguard.esm","hearthfires.esm","dragonborn.esm"};
    if (input.value("game") == "skyrimvr") primary << "skyrimvr.esm";
    QJsonArray rows;
    QJsonObject counts;
    QSet<QString> names;
    QMap<qint64,QString> order;
    bool known = flag(input,"orderKnown");
    auto push = [&](const QString& name, const QString& state) {
        const auto pos = rows.size()+1;
        rows.append(QJsonObject{{"plugin",name},{"state",state},{"loadOrderLine",qint64(pos)}});
        increment(counts,state);
    };
    for (const auto& master : primary) {
        auto pos = files.constFind("Data/"+master);
        if (pos != files.cend() && pos->deployed) push(pos->path,"implicit");
    }
    for (const auto& value : array(input,"plugins")) {
        const auto item = value.toObject();
        const auto name = required(item,"name");
        const auto key = folded(name);
        check(validPart(name) && pluginFile(key) && !names.contains(key), "Invalid or duplicate plugin");
        names.insert(key);
        if (primary.contains(key)) continue;
        const auto it = files.constFind("Data/"+key);
        const bool present = it!=files.cend() && it->deployed;
        const bool deployed = flag(item,"deployed");
        const auto enabled = item.value("enabled");
        if (deployed != present || (present && !enabled.isBool())) {
            out.gap("unknownPluginState",name);
            known = false;
        }
        if (!enabled.toBool()) continue;
        const auto n = item.value("index").toInteger(-1);
        if (n<0 || order.contains(n) || !deployed || !present) {
            known = false;
            out.gap("unverifiedPluginPosition",name);
            continue;
        }
        order.insert(n,name);
    }
    for (auto it=files.cbegin(); it!=files.cend(); ++it) {
        if (!it.key().startsWith("Data/") || !it->deployed || it.key().count('/')!=1) continue;
        const auto key = it.key().mid(5);
        if (!pluginFile(key) || primary.contains(key) || names.contains(key)) continue;
        out.gap("unlistedPlugin",it->path);
        known = false;
    }
    for (const auto& name : order) push(name,"implicit");
    if (!known) out.gap("incompletePluginOrder",profile);
    return {{"profile",profile},{"complete",known},{"plugins",rows},{"pluginCounts",counts}};
}

QJsonObject Deployment::report() {
    check(input.value("schema") == "vortex-bridge/input/1", "Unsupported inventory version");
    const auto game = required(input,"game");
    check(game == "skyrimse" || game == "skyrimvr", "Unsupported game");
    const auto instance = required(input,"instance");
    out.projection.name = required(input,"profile");
    check(root.size() > 3 && staging.size() > 3 && LocalFolder(root).exists() && LocalFolder(staging).exists() &&
          !(folded(root)+'\\').startsWith(folded(staging)+'\\') &&
          !(folded(staging)+'\\').startsWith(folded(root)+'\\'), "Invalid or overlapping roots");
    if (input.value("pending") != false) out.gap("pendingOrUnknownDeployment",out.projection.name);
    for (const auto& target : array(input,"targets")) destination(target.toObject());
    check(prefixes.value("") == "Data/", "Missing standard Data target");
    for (const auto& mod : std::as_const(rules.mods)) candidates(mod);
    for (auto it=rows.cbegin(); it!=rows.cend(); ++it) resolve(it.key(), it.value());
    const auto record = pluginRecord(input,rows,out);
    out.projection.complete = out.complete;
    Findings findings;
    Cache cache;
    Assets assets(out.inventory,out.projection,cache,findings);
    PinnedInputs pins;
    ArchivePlan plan;
    // No MO2 archives.txt, guessed per-user INI or synthetic VFS observation.
    plan.primary = primaryOrder(root, QString{}, game=="skyrimvr",pins);
    const auto analysis = review(assets,{game=="skyrimvr",record,plan,{},{},{}});
    QJsonObject advice;
    collectAdvice(findings,advice);
    pins.releaseFolders();
    evidence.verify();
    pins.recheck();
    return {{"schema","vortex-bridge/report/1"},{"instance",instance},{"game",game},
        {"profile",out.projection.name},{"profileName",input.value("profileName")},{"method",input.value("method")},
        {"hostVersion",input.value("hostVersion")},{"pluginOrder",record},
        {"pending",input.value("pending")},{"managerRechecked",false},{"deploymentComplete",out.complete},
        {"issues",out.issues},{"counts",out.counts},{"files",out.files},{"mods",input.value("mods")},
        {"plugins",input.value("plugins")},{"research",analysis},{"recommendations",advice},
        {"archiveBasis","game-defaults-and-plugin-stems"},{"source","physical"},{"liveVerified",false}};
}
}

QJsonObject inspect(const QJsonObject& input) { return Deployment(input).report(); }
}
