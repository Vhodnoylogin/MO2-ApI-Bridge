#include "generator_inputs.h"
#include "saved_layout.h"
#include <QRegularExpression>
#include <algorithm>
#include <stdexcept>

namespace research {
bool generatorModule(const QString& key) {
    return key.startsWith("nemesis_engine/mod/") || key.startsWith("pandora_engine/mod/");
}
bool pluginFile(const QString& key) {
    return key.endsWith(".esm") || key.endsWith(".esp") || key.endsWith(".esl");
}
bool generatorInput(const QString& key) {
    if (key.endsWith(".osp") || pluginFile(key)) return true;
    if (generatorModule(key)) return key.endsWith("/info.ini") || key.endsWith("/0_master/#0106.txt");
    if (key.endsWith(".hkx"))
        return key.contains("/behaviors/") || key.contains("/characters/") || key.contains("/characters female/");
    if (key.startsWith(bodySlideRoot)) {
        const auto name = key.mid(qstrlen(bodySlideRoot));
        return name == "config.xml" || name == "buildselection.xml" ||
            name == "bodyslide.exe" || name == "bodyslidex64.exe";
    }
    return key == pgManifest || key == activeModules || key == previousOutput ||
           (key.startsWith(ostimRoot) && key.endsWith(".json"));
}
QString booleanText(bool value) { return value ? "True" : "False"; }
QString listText(const QStringList& list) {
    QStringList items;
    for (const auto& value : list) {
        const QChar quote = value.contains('\'') && !value.contains('"') ? '"' : '\'';
        items << quote + QString(value).replace("\\", "\\\\").replace(quote, QString('\\') + quote)
                    .replace("\n", "\\n").replace("\r", "\\r").replace("\t", "\\t") + quote;
    }
    return '[' + items.join(", ") + ']';
}
QString physicalPath(const QString& indexedPath) {
    // Only unwrap prefixes added by Layer::filePath. LocalFolder still
    // validates the drive, components and each ancestor on every read.
    return indexedPath.startsWith("\\\\?\\") ? indexedPath.mid(4) : indexedPath;
}
void increment(QJsonObject& counts, const QString& name, qint64 amount) {
    counts.insert(name, counts.value(name).toInteger() + amount);
}
void ProviderMap::add(const QString& key, Provider ref) {
    auto& list = chains[key];
    if (list.isEmpty()) keys.append(key);
    list.append(ref);
}
const Provider* ProviderMap::first(const QString& key) const {
    auto it = chains.constFind(key);
    return it == chains.cend() ? nullptr : &it->first();
}
QString GeneratorEvidence::path(Provider p) const { return source(p).filePath(*p.file); }
void GeneratorEvidence::finding(const QString& rule, const QString& subject, const QString& detail, QJsonObject extra) {
    extra.insert("rule", rule);
    extra.insert("subject", subject);
    extra.insert("detail", detail);
    findings.append(extra);
}
void GeneratorEvidence::issue(const QString& path, const QString& reason, const QString& kind, bool alternative) {
    (alternative ? alternatives : issues).append(QJsonObject{{"path", path}, {"reason", reason}, {"kind", kind}});
}
std::optional<QByteArray> GeneratorEvidence::read(const QString& path, bool optional, int limit, bool alternative) {
    if (!docOffsets.contains(path)) {
        docOffsets.insert(path, docs.size());
        docs.append(QJsonObject{});
    }
    QJsonObject row{{"path", path}, {"status", "unreadable"}};
    std::optional<QByteArray> raw;
    try {
        raw = pins.read(physicalPath(path), limit);
        if (raw) {
            row.insert("status", "present");
            row.insert("bytes", raw->size());
            row.insert("sha256", sha256(*raw));
        } else {
            row.insert("status", "missing");
            if (!optional) issue(path, "missing", "read", alternative);
        }
    } catch (const std::runtime_error& e) { issue(path, QString::fromUtf8(e.what()), "read", alternative); }
    docs[docOffsets.value(path)] = row;
    return raw;
}

GeneratorEvidence::GeneratorEvidence(const PhysicalIndex& inventory, const Projection& selected,
                                     const QJsonObject& report, const QJsonObject& row, PinnedInputs& inputs)
    : index(inventory), profile(selected), saved(report), record(row), pins(inputs) {
    const auto coverage = index.coverage(&profile);
    projectionComplete = coverage.value("complete").toBool();
    alternativesComplete = coverage.value("alternativesComplete").toBool();
    auto add = [&](QJsonArray& output, const QJsonArray& rows) {
        for (const auto& item : rows) {
            auto entry = item.toObject();
            entry.insert("kind", "read");
            output.append(entry);
        }
    };
    add(issues, coverage.value("issues").toArray());
    add(alternatives, coverage.value("alternativeIssues").toArray());
}

void GeneratorEvidence::collect() {
    QHash<QString, qsizetype> winners;
    ordered = profile.layers;
    const QSet<qsizetype> active(ordered.cbegin(), ordered.cend());
    layers.resize(index.sources.size());
    for (qsizetype i = 0; i < index.sources.size(); ++i)
        if (!active.contains(i)) ordered.append(i);
    static const QRegularExpression output("\\boutput\\b", QRegularExpression::CaseInsensitiveOption |
                                          QRegularExpression::UseUnicodePropertiesOption);
    for (qsizetype priority = 0; priority < ordered.size(); ++priority) {
        const auto i = ordered.at(priority);
        const auto& src = index.sources.at(i);
        const bool on = priority < profile.layers.size();
        const auto state = profile.states.constFind(folded(src.name));
        const auto enabled = src.kind != "mod" ? QJsonValue(true) :
            state == profile.states.cend() ? QJsonValue() : QJsonValue(*state);
        qint64 wins = 0, resources = 0, plugins = 0;
        QJsonObject overridden;
        QStringList names;
        for (const auto& file : src.files) {
            const bool data = file.key.startsWith("Data/");
            const auto key = file.key.mid(5);
            const bool top = data && !key.contains('/');
            const bool plugin = top && pluginFile(key);
            plugins += plugin;
            if (top && key.endsWith(".bsa")) archiveNames.insert(key);
            if (on) {
                const auto winner = winners.constFind(file.key);
                if (winner == winners.cend()) {
                    winners.insert(file.key, i);
                    ++wins;
                    resources += !plugin;
                } else {
                    const auto& name = index.sources.at(*winner).name;
                    if (!overridden.contains(name)) names.append(name);
                    increment(overridden, name);
                }
            } else if (!key.endsWith(".osp") && !key.startsWith(bodySlideRoot)) continue;
            if (data && generatorInput(key)) (on ? files : inactive).add(key, {i, &file});
        }
        auto& item = layers[i];
        item = {{"name", src.name}, {"kind", src.kind}, {"path", src.path}, {"enabled", enabled},
                {"priority", on ? QJsonValue(priority) : QJsonValue()}, {"files", src.files.size()},
                {"plugins", plugins}, {"wins", wins}, {"resources", src.files.size() - plugins},
                {"winningResources", resources}};
        if (!on || src.kind != "mod") continue;
        if (src.files.isEmpty()) {
            const bool meta = read(childPath(src.path, "meta.ini"), true).has_value();
            item.insert("metaIni", meta);
            if (output.match(src.name).hasMatch())
                finding("generator_empty_layer", src.name, "No usable files. meta.ini present: " + booleanText(meta));
        } else if (!wins) {
            item.insert("overriddenBy", overridden);
            finding("layer_fully_overridden", src.name, QString::number(src.files.size()) +
                    " paths. Winners: " + names.join(", "));
        }
    }
}

QJsonArray GeneratorEvidence::bindings() {
    QStringList order;
    QHash<QString, QJsonObject> plugins;
    const auto rows = record.value("plugins").toArray();
    for (const auto& row : rows) {
        const auto plugin = row.toObject();
        const auto key = folded(plugin.value("plugin").toString());
        if (!plugins.contains(key)) order << key;
        plugins.insert(key, plugin);
    }
    QJsonArray result;
    QSet<QString> physical;
    for (qsizetype i = 0; i < index.sources.size(); ++i) {
        const auto& src = index.sources.at(i);
        const auto& item = layers.at(i);
        for (const auto& file : src.files) {
            if (!file.key.startsWith("Data/") || file.key.indexOf('/', 5) >= 0 || !pluginFile(file.key)) continue;
            const auto key = file.key.mid(5);
            physical.insert(key);
            const auto state = plugins.value(key).value("state").toString("unknown");
            const auto winner = files.first(key);
            const bool selected = winner && winner->layer == i;
            result.append(QJsonObject{{"plugin", file.relative}, {"source", src.name}, {"kind", src.kind},
                {"enabled", item.value("enabled")}, {"state", state}, {"priority", item.value("priority")},
                {"winner", winner ? QJsonValue(source(*winner).name) : QJsonValue()},
                {"path", src.filePath(file)}, {"selected", selected}, {"resources", item.value("resources")},
                {"winningResources", item.value("winningResources")}});
            const auto wins = item.value("winningResources").toInteger();
            if (selected && state == "unstarred" && wins)
                finding("plugin_unstarred_with_resources", file.relative, src.name + " has " +
                        QString::number(wins) + " winning resource paths");
        }
    }
    for (const auto& key : std::as_const(order)) {
        const auto row = plugins.value(key);
        const auto state = row.value("state");
        if (!physical.contains(key)) {
            QJsonObject missing{{"plugin", row.value("plugin")}, {"state", state}, {"selected", false}};
            for (auto field : {"source", "kind", "enabled", "priority", "winner", "path", "resources", "winningResources"})
                missing.insert(field, QJsonValue::Null);
            result.append(missing);
        }
        if (!files.first(key) && (state == "starred" || state == "implicit"))
            finding("plugin_missing_active_source", row.value("plugin").toString(), "No active loose provider");
    }
    return result;
}

QJsonObject GeneratorEvidence::inspect(const MeshArchives& archives) {
    collect();
    const auto config = settings();
    const auto links = bindings();
    const auto [game, pandora] = behaviors(*this, links);
    const auto bs = bodySlide(*this, config);
    const auto pg = parallax(*this, archives);
    bool complete = projectionComplete;
    for (const auto& entry : std::as_const(issues))
        if (entry.toObject().value("kind") == "read") complete = false;
    QJsonArray active, disabled;
    for (auto i : std::as_const(ordered)) {
        const auto& item = layers.at(i);
        (item.value("priority").isNull() ? disabled : active).append(item);
    }
    return {{"schema", "mo2-bridge/generators/1"}, {"profile", profile.name}, {"atomic", false},
            {"complete", complete && issues.isEmpty()}, {"readComplete", complete}, {"issues", issues},
            {"documents", docs}, {"alternativeIssues", alternatives}, {"alternativesComplete", alternatives.isEmpty()},
            {"settings", config}, {"layers", active}, {"inactiveLayers", disabled}, {"pluginBindings", links},
            {"behaviors", game}, {"pandora", pandora}, {"bodyslide", bs}, {"pg", pg}, {"findings", findings}};
}

QJsonObject generatorReport(const QJsonObject& saved, const QString& name) {
    if (name.isEmpty()) throw std::runtime_error("Expected a single saved profile");
    const PhysicalIndex index(saved);
    for (qsizetype i = 0; i < index.profiles.size(); ++i) {
        const auto& profile = index.profiles.at(i);
        if (profile.name != name) continue;
        PinnedInputs pins;
        const auto row = saved.value("profiles").toArray().at(i).toObject();
        auto report = GeneratorEvidence(index, profile, saved, row, pins).inspect();
        pins.recheck();
        index.recheck();
        report.insert("source", "physical");
        report.insert("archiveMembers", "not-inspected");
        return report;
    }
    throw std::runtime_error("Expected the indexed saved profile");
}
}
