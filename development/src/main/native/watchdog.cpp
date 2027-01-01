#include "runtime_paths.h"
#include "watchdog.h"
#include "guarded_file.h"
#include "text.h"
#include <QUuid>
#include <QRegularExpression>

namespace bridge::environment::watchdog {
using research::LocalFolder;
namespace {
QString leaf(const QString& path) { return path.section('\\', -1); }

QJsonObject payload(const QString& root, bool staging) {
    auto items = scan(root, Kind::Plain).files;
    if (staging) items.remove("meta.ini");
    for (const auto& name : items.keys())
        require(leaf(join(root, name)).compare("meta.ini", Qt::CaseInsensitive) != 0,
                "Unexpected metadata in File Watchdog input");
    return items;
}

void checkMod(const QString& directory) {
    const auto metadata = join(directory, "meta.ini");
    require(linkCount(metadata) == 1 && readFile(metadata).contains("FW-owned generated runtime output"),
            "File Watchdog destination is not manager-owned");
}

QJsonArray history(const QJsonObject& manifest) {
    require(manifest.value("history").isArray(), "Invalid File Watchdog history");
    return manifest.value("history").toArray();
}

// Match the plugin's actual journal to each item without maintaining a
// second list of match rules or guessing where an unknown file should go.
QString destination(const QJsonArray& actions, const QStringList& outputs, const QString& source,
                    const QString& name, bool staging) {
    const auto input = key(join(source, name));
    QString found;
    qsizetype longest = 0;
    for (const auto& item : actions) {
        const auto row = item.toObject();
        const auto action = row.value("action").toString();
        if (staging ? (action != "moved out of runtime staging" && action != "moved unclassified runtime staging files")
                    : (action != "moved out of Overwrite" && action != "moved remaining Overwrite files")) continue;
        const auto link = key(row.value("link").toString());
        // The final journal entry covers only the leftovers. Its source
        // directory is a prefix of every route processed before it.
        const bool leftovers = action == "moved unclassified runtime staging files" ||
                               action == "moved remaining Overwrite files";
        require(leftovers ? link == key(source) : below(link, source), "Unexpected File Watchdog journal root");
        if (link.size() < longest) continue;
        if (input != link && !below(input, link)) continue;
        const auto actual = key(row.value("target").toString()) + input.mid(link.size());
        for (const auto& output : outputs) if (key(join(output, name)) == actual) {
            require(link.size() > longest && row.value("ownership") == "fw-owned", "Ambiguous File Watchdog action");
            longest = link.size();
            found = output;
        }
    }
    require(!found.isEmpty(), "File Watchdog did not record a destination for " + name);
    return found;
}

QList<QByteArray> rows(QByteArray data) {
    auto lines = data.replace("\r\n", "\n").split('\n');
    if (!lines.isEmpty() && lines.last().isEmpty()) lines.removeLast();
    return lines;
}
}

Files::Files(const Layout& layout, const QString& leaseId)
    : lease(leaseId), metadata(dataPath(layout, "file_watchdog", layout.profile)),
      modlist(join(profilePath(layout, layout.profile), "modlist.txt")),
      destinations(watchdogNames(layout)), host(layout) {
    require(host.profile == host.profile.trimmed() && !host.profile.endsWith('.'),
            "File Watchdog profile suffix is ambiguous");
    binding = watchdogBindings(host, host.profile).watchdog;
    require(binding.value("enabled") == true, "File Watchdog not enabled");
    const auto runtime = destinations.takeFirst();
    if (folder(runtime)) {
        require(lease.isEmpty() && binding.value("staging") == leaf(runtime), "Unbound File Watchdog staging");
        staging = runtime;
        checkMod(staging);
        stagingMetadata = readFile(join(staging, "meta.ini"));
        roots.insert(staging, LocalFolder(staging).id());
        require(payload(staging, true).isEmpty(), "File Watchdog staging has pre-existing files");
    } else require(binding.value("staging").toString().isEmpty(), "Unexpected File Watchdog staging path");
    require(research::children(host.overwrite).isEmpty(), "File Watchdog requires an empty Overwrite before launch");
    for (const auto& directory : {host.overwrite, host.mods, host.plugins, profilePath(host, host.profile)}) {
        for (const auto& parent : roots.keys()) {
            if (parent == staging && directory == host.mods) continue;
            require(key(directory) != key(parent) && !below(directory, parent) && !below(parent, directory),
                    "Overlapping File Watchdog roots");
        }
        roots.insert(directory, LocalFolder(directory).id());
    }
    if (!lease.isEmpty())
        require(QRegularExpression(R"(\A[0-9a-f]{32}\z)").match(lease).hasMatch() &&
                host.profile.startsWith("Autotest-") && roots[host.mods].volume == roots[host.plugins].volume,
                "Cannot retain File Watchdog test results");
    if (folder(metadata)) {
        require(lease.isEmpty(), "File Watchdog test data already exists");
        roots.insert(metadata, LocalFolder(metadata).id());
    }
    order = readFile(modlist);
    previous = optional(join(metadata, "managed_routes.json"));
    if (previous) history(parseObject(*previous));
    for (const auto& path : destinations) if (folder(path)) {
        require(lease.isEmpty(), "File Watchdog test output already exists");
        checkMod(path);
        roots.insert(path, LocalFolder(path).id());
    }
    checkBoundary();
}

void Files::checkBoundary() const {
    require(watchdogBindings(host, host.profile).watchdog == binding, "File Watchdog binding changed");
    for (auto it = roots.begin(); it != roots.end(); ++it)
        require(LocalFolder(it.key()).id() == it.value(), "File Watchdog directory changed");
    const auto names = watchdogNames(host);
    for (const auto& path : names)
        require(folder(path) == roots.contains(path), "File Watchdog output set changed");
    if (const auto bytes = optional(join(metadata, "output_layout.json")))
        require(parseObject(*bytes).value("layout") == "profile", "Shared File Watchdog layout");
    require(!optional(join(metadata, "fw_operation.lock")) && linkCount(modlist) == 1 &&
            readFile(modlist) == order && optional(join(metadata, "managed_routes.json")) == previous,
            "File Watchdog inputs changed");
    if (!staging.isEmpty()) {
        checkMod(staging);
        require(optional(join(staging, "meta.ini")) == stagingMetadata, "File Watchdog staging ownership changed");
    }
}

bool Files::collect(qint64 started, qint64 exited) {
    require(started > 0 && exited >= started, "File Watchdog needs a confirmed exit interval");
    checkBoundary();
    require(folder(metadata) == roots.contains(metadata), "File Watchdog profile appeared during run");
    inputs = payload(host.overwrite, false);
    if (!staging.isEmpty()) staged = payload(staging, true);
    if (inputs.isEmpty() && staged.isEmpty()) {
        require(research::children(host.overwrite).isEmpty(), "Unattributed empty folders in Overwrite");
        return false;
    }
    scan(metadata, Kind::Plain); // reject redirected or shared manager files before opening its tool
    QMap<QString, QJsonValue> existing;
    QSet<QString> seen;
    for (const auto& path : destinations) if (roots.contains(path)) {
        checkMod(path);
        const auto files = scan(path, Kind::Plain);
        prior.insert(path, files);
        for (auto it = files.files.begin(); it != files.files.end(); ++it) {
            const auto name = research::folded(it.key());
            if (existing.contains(name) && existing.value(name) != it.value()) existing.insert(name, QJsonValue::Null);
            else existing.insert(name, it.value());
        }
    }
    auto accept = [&](const QString& path, const QJsonObject& items) {
        for (auto it = items.begin(); it != items.end(); ++it) {
            const auto absolute = join(path, it.key());
            const auto stamp = files::stamp(absolute);
            const auto name = research::folded(it.key());
            require(stamp.regular && stamp.created >= started && stamp.created <= exited &&
                    stamp.modified >= started && stamp.modified <= exited && !seen.contains(name),
                    "Ambiguous File Watchdog input: " + it.key());
            seen.insert(name);
            identities.insert(absolute, stamp);
            require(!existing.contains(name) || existing.value(name) == it.value(),
                    "Existing File Watchdog output differs: " + it.key());
        }
    };
    accept(staging, staged);
    accept(host.overwrite, inputs);
    return true;
}

void Files::verifyPayload(const QString& path, const QJsonObject& expected, bool runtime) const {
    require(payload(path, runtime) == expected, "File Watchdog input changed after exit");
    for (const auto& name : expected.keys()) {
        const auto absolute = join(path, name);
        require(files::stamp(absolute) == identities.value(absolute), "File Watchdog file replaced after exit");
    }
}

void Files::verifyInputs() const {
    checkBoundary();
    for (auto it = prior.begin(); it != prior.end(); ++it)
        require(scan(it.key(), Kind::Plain) == it.value(), "File Watchdog destination changed");
    verifyPayload(host.overwrite, inputs, false);
    if (!staging.isEmpty()) verifyPayload(staging, staged, true);
}

void Files::confirmDrained() const {
    for (const auto& directory : {host.overwrite, staging}) {
        if (directory.isEmpty()) continue;
        require(LocalFolder(directory).id() == roots.value(directory), "File Watchdog input directory replaced");
    }
    require(research::children(host.overwrite).isEmpty(), "Unclaimed output appeared in Overwrite");
    if (!staging.isEmpty())
        require(payload(staging, true).isEmpty() && optional(join(staging, "meta.ini")) == stagingMetadata,
                "File Watchdog staging is no longer empty or its ownership changed");
}

QJsonObject Files::sort(const Invoke& invoke) {
    verifyInputs();
    if (!staged.isEmpty()) {
        invoke(true);
        require(payload(staging, true).isEmpty(), "File Watchdog staging incomplete");
        verifyPayload(host.overwrite, inputs, false);
    }
    if (!inputs.isEmpty()) invoke(false);
    confirmDrained();
    const auto manifest = document(join(metadata, "managed_routes.json"));
    watchdogBindings(host, host.profile);
    auto actions = history(manifest);
    const auto original = previous ? parseObject(*previous) : QJsonObject{};
    require(manifest.value("routes").toArray() == original.value("routes").toArray(), "File Watchdog routes changed");
    for (const auto& old : original.value("history").toArray()) {
        require(!actions.isEmpty() && actions.first() == old, "File Watchdog replaced its history");
        actions.removeFirst();
    }
    QMap<QString, QJsonObject> expected;
    auto locate = [&](const QString& root, const QJsonObject& items, bool runtime) {
        for (auto it = items.begin(); it != items.end(); ++it)
            expected[destination(actions, destinations, root, it.key(), runtime)].insert(it.key(), it.value());
    };
    locate(staging, staged, true);
    locate(host.overwrite, inputs, false);
    QMap<QString, Inventory> moved;
    QJsonObject results;
    for (const auto& path : destinations) {
        if (!expected.contains(path) && !prior.contains(path)) {
            require(!folder(path), "Unexpected new File Watchdog mod");
            continue;
        }
        checkMod(path);
        auto now = scan(path, Kind::Plain);
        auto wanted = prior.value(path).files;
        for (auto it = expected[path].constBegin(); it != expected[path].constEnd(); ++it) wanted.insert(it.key(), it.value());
        if (!prior.contains(path)) wanted.insert("meta.ini", now.files.value("meta.ini"));
        require(now.files == wanted, "File Watchdog output differs from its input");
        if (expected[path].isEmpty()) continue;
        moved.insert(path, now);
        results.insert(leaf(path), QJsonObject{{"files", expected[path].size()}, {"sha256", digest(expected[path])}});
    }
    QJsonObject reply{{"state", "sorted"}, {"verified", true}, {"stagingFiles", staged.size()},
                      {"overwriteFiles", inputs.size()}, {"outputs", results}, {"journalSha256", digest(actions)}};
    if (!lease.isEmpty()) {
        const auto records = scan(metadata, Kind::Plain);
        const QSet<QString> allowed{"detection_cache.json", "ui_colors.json", "managed_routes.json"};
        for (const auto& name : records.files.keys()) require(allowed.contains(name), "Unexpected Watchdog metadata");
        require(records.directories.size() == 1, "Unexpected Watchdog data directory");
        reply.insert("archiveDirectory", archive(moved, records));
    }
    return reply;
}

QString Files::archive(const QMap<QString, Inventory>& moved, const Inventory& records) {
    // FW inserts its new output mods into the disposable modlist. It may
    // insert the shared shader output twice. Only undo those exact additions.
    const auto edited = readFile(modlist);
    QSet<QByteArray> inserted, required;
    for (const auto& path : moved.keys()) required.insert("+" + leaf(path).toUtf8());
    QList<QByteArray> keep;
    for (const auto& row : rows(edited)) {
        if (required.contains(row)) inserted.insert(row);
        else keep.append(row);
    }
    require(required == inserted && keep == rows(order), "Unrelated profile change during File Watchdog sorting");
    const auto home = runtime::storage(host.plugins, true,
        {{"game", host.game}, {"profiles", host.profiles}, {"mods", host.mods}, {"overwrite", host.overwrite}});
    const auto root = resultChild(home, "watchdog-results");
    const auto to = resultChild(resultChild(root, lease), QUuid::createUuid().toString(QUuid::Id128), true);
    archivePath = to.path();
    auto preserve = [&](const QString& from, const Inventory& expected) {
        const auto target = research::childPath(to.path(), leaf(from));
        const auto identity = LocalFolder(from).id();
        require(scan(from, Kind::Plain) == expected, "File Watchdog result changed before preservation");
        files::moveDirectory(from, identity, target);
        require(LocalFolder(target).id() == identity && scan(target, Kind::Plain) == expected,
                "Cannot confirm File Watchdog archive");
    };
    for (auto it = moved.begin(); it != moved.end(); ++it) preserve(it.key(), it.value());
    preserve(metadata, records);
    files::Guard(modlist, files::stamp(modlist), research::sha256(edited)).replace(order);
    require(readFile(modlist) == order, "Disposable profile order not restored");
    return to.path();
}
}
