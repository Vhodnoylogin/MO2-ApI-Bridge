#include "assets.h"
#include <algorithm>

namespace research::compat {
QString normalized(QString name) {
    auto path = folded(name).replace('\\', '/');
    if (path.startsWith("data/")) path.remove(0, 5);
    while (path.startsWith('/')) path.remove(0, 1);
    while (path.endsWith('/')) path.chop(1);
    if (path.contains(':') || path.split('/').contains("..")) fail("unsafe relative asset");
    return path;
}

void Findings::add(const QString& level, const QString& rule, const QString& subject, QJsonObject details) {
    details.insert("level", level);
    details.insert("rule", rule);
    details.insert("subject", subject);
    rows.append(std::move(details));
}

QJsonArray Findings::ordered(QJsonObject& counts) {
    static const QStringList levels{"error", "gap", "risk", "review"};
    struct SortKey { qsizetype severity; QString rule, subject; qsizetype pos; };
    QList<SortKey> keys;
    for (qsizetype i = 0; i < rows.size(); ++i) {
        const auto& item = rows.at(i);
        const auto level = item.value("level").toString();
        increment(counts, level);
        keys.append({levels.indexOf(level), item.value("rule").toString(), folded(item.value("subject").toString()), i});
    }
    std::sort(keys.begin(), keys.end(), [](const SortKey& a, const SortKey& b) {
        return std::tie(a.severity, a.rule, a.subject, a.pos) < std::tie(b.severity, b.rule, b.subject, b.pos);
    });
    QJsonArray result;
    for (const auto& key : std::as_const(keys)) result.append(rows.at(key.pos));
    return result;
}

Assets::Assets(const PhysicalIndex& input, const Projection& row, Cache& shared, Findings& output)
    : cache(shared), index(input), profile(row), findings(output) {
    QSet<QString> rootFiles;
    for (const auto layer : profile.layers) {
        for (const auto& file : index.sources.at(layer).files) {
            if (file.key.startsWith("Root/")) { rootFiles.insert(file.key); continue; }
            const auto key = file.key.mid(5);
            if (supportedMember(key) || pluginFile(key) || key.endsWith(".bsa") || key.endsWith(".dll") ||
                key.endsWith(".ini") || key.endsWith(".json")) files.add(key, {layer, &file});
        }
    }
    roots = rootFiles.size();
    std::sort(files.keys.begin(), files.keys.end());
    for (const auto& name : std::as_const(files.keys)) {
        indexAsset(name);
        if (name.startsWith("skse/plugins/") && name.endsWith(".dll") && name.count('/') == 2) dlls << name;
        else if (name.endsWith("_distr.ini")) distributions << name;
        if (name.endsWith(".ini") || name.endsWith(".json") || name.endsWith(".xml")) configs << name;
    }
}

void Assets::indexAsset(const QString& name) {
    if (name.startsWith("scripts/") && name.endsWith(".pex") && name.count('/') == 1) scripts << name;
    else if (name.startsWith("meshes/") && name.endsWith(".nif")) meshes << name;
    else if (name.endsWith(".hkx")) animations << name;
}

const Provider& Assets::winner(const QString& name) const {
    const auto p = files.first(name);
    if (!p) fail("Missing indexed provider for " + name);
    return *p;
}

std::pair<QString, QString> Assets::modSource(const QString& key) const {
    if (auto file = files.first(key)) return {source(*file), {}};
    const auto list = locations.constFind(key);
    if (list == locations.cend()) return {};
    const auto& archive = list->last().archive;
    return {mounts.value(archive) == "plugin_stem" ? source(winner(archive)) : QString(), archive};
}

void Assets::mount(const QJsonObject& saved, const QStringList& active, PinnedInputs& pins) {
    const auto paths = saved.value("paths").toObject();
    const auto vr = saved.value("game") == "Skyrim VR";
    const auto folder = childPath(paths.value("profiles").toString(), profile.name);
    QStringList primary;
    QSet<QString> hints, available, mounted;
    try {
        primary = primaryOrder(paths.value("game").toString(), folder, vr, pins);
        for (const auto& line : archiveLines(childPath(folder, "archives.txt"), pins)) hints.insert(line.trimmed());
    } catch (const std::runtime_error& e) {
        findings.add("gap", "archive_config", profile.name, {{"reason", QString::fromUtf8(e.what())}});
        primary.clear();
        hints.clear();
    }
    for (const auto& key : std::as_const(files.keys))
        if (key.endsWith(".bsa")) available.insert(key);
    if (primary.isEmpty()) findings.add("gap", "base_archives_unconfirmed", profile.name);
    for (const auto& name : sorted(QSet<QString>(primary.cbegin(), primary.cend()) - available))
        findings.add("review", "listed_archive_missing", name);
    const Mounts candidates(primary, available, active, vr, hints);
    for (const auto& key : candidates.order) {
        const auto table = read("archive", winner(key), [](Bytes bytes) { return Archive(bytes); });
        if (!table) continue;
        mounts.insert(key, candidates.origins.value(key));
        mounted.insert(key);
        order << key;
        for (const auto& name : table->keys) {
            if (!contains(name)) indexAsset(name);
            locations[name].append({key, table->members.value(name)});
        }
    }
    const auto unlisted = sorted(mounted - hints);
    if (!hints.isEmpty() && !unlisted.isEmpty())
        findings.add("review", "archive_list_difference", profile.name,
                     {{"count", unlisted.size()}, {"archives", strings(unlisted)}, {"extra", strings(sorted(hints - mounted))}});
}

QByteArray Assets::payload(const Location& item) {
    auto& view = opened[item.archive];
    if (!view) {
        const auto ref = winner(item.archive);
        view = std::make_shared<LocalMapping>(physicalPath(path(ref)), ref.file->size, ref.file->modified);
    }
    return item.member.read(view->bytes());
}

void Assets::verify() const {
    for (const auto& view : opened) if (view) view->verify();
}

QJsonObject Assets::report() {
    for (auto it = limits.cbegin(); it != limits.cend(); ++it) {
        const auto examples = sorted(it.value()).mid(0, 4);
        QJsonObject providers;
        for (const auto& name : examples) {
            if (const auto loose = files.first(name)) providers.insert(name, source(*loose));
            else {
                QJsonArray candidates;
                for (const auto& item : locations.value(name)) candidates.append(item.archive);
                providers.insert(name, candidates);
            }
        }
        findings.add("review", "resource_read_limit", it.key().first,
            {{"reason", it.key().second}, {"count", it->size()}, {"examples", strings(examples)}, {"providers", providers}});
    }
    auto result = coverage;
    result.insert("inferredWinners", multiple);
    return result;
}
}
