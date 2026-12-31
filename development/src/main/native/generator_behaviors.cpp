#include "generator_inputs.h"
#include "observation.h"
#include <QMap>
#include <QRegularExpression>
#include <algorithm>

namespace research {
namespace {
const QString actors = "meshes/actors/character/";
std::optional<QStringList> selectedModules(GeneratorEvidence& ev) {
    const auto first = ev.files.first(activeModules);
    if (!first) return {};
    const auto path = ev.path(*first);
    const auto value = ev.json(path);
    if (!value.isArray()) {
        ev.issue(path, "Expected an array of module states");
        return {};
    }
    const auto rows = value.toArray();
    QSet<QString> seen;
    QStringList selected;
    for (const auto& item : rows) {
        const auto row = item.toObject();
        const auto code = folded(row.value("code").toString());
        if (code.isEmpty() || !row.value("active").isBool() || seen.contains(code)) {
            ev.issue(path, "Invalid or duplicate module state");
            return {};
        }
        seen.insert(code);
        if (row.value("active").toBool()) selected << code;
    }
    return selected;
}

QString textInput(GeneratorEvidence& ev, const QString& path) {
    const auto raw = ev.read(path);
    if (!raw) return {};
    if (const auto text = utf8(*raw)) return *text;
    ev.issue(path, "Invalid UTF-8");
    return {};
}

QJsonArray history(GeneratorEvidence& ev, int& missing) {
    const auto first = ev.files.first(previousOutput);
    if (!first) return {};
    const auto path = ev.path(*first);
    QJsonArray rows;
    for (const auto& line : textInput(ev, path).split(QRegularExpression("[\\r\\n]+"), Qt::SkipEmptyParts)) {
        if (line.trimmed().isEmpty()) continue;
        const auto parts = folded(line.trimmed().replace('\\', '/')).split('/');
        QString key;
        try {
            const auto offset = parts.indexOf("meshes");
            if (offset >= 0) key = proof::dataPath(parts.mid(offset).join('/'));
        } catch (const std::runtime_error&) {} // Historical paths are labels only.
        if (key.isEmpty()) {
            ev.issue(path, "Unrecognised historical output path");
            continue;
        }
        const auto chain = ev.files.chains.value(key);
        QString state;
        if (!generatorInput(key)) {
            state = "uninspected";
            ev.issue(path, "Unsupported output type: " + key);
        } else if (chain.isEmpty()) {
            state = "missing";
            ++missing;
        } else if (chain.first().layer == first->layer) state = "same-layer";
        else if (std::any_of(chain.begin(), chain.end(), [&](Provider p){ return p.layer == first->layer; }))
            state = "overridden";
        else state = "other-layer";
        rows.append(QJsonObject{{"path", key}, {"state", state}, {"source", ev.source(*first).name},
                    {"winner", chain.isEmpty() ? QJsonValue() : QJsonValue(ev.source(chain.first()).name)}});
    }
    return rows;
}

QJsonObject markers(GeneratorEvidence& ev) {
    QJsonObject result;
    for (const auto name : {"characters/defaultmale.hkx", "characters female/defaultfemale.hkx"}) {
        const auto key = actors + name;
        const auto first = ev.files.first(key);
        if (!first) continue;
        if (const auto raw = ev.read(ev.path(*first))) {
            const auto lower = raw->toLower();
            result.insert(key.section('/', -1), QJsonObject{{"source", ev.source(*first).name}, {"path", key},
                          {"bfco", lower.count("bfco_")}, {"mco", lower.count("mco_")}});
        }
    }
    return result;
}

QJsonArray frameworks(GeneratorEvidence& ev, const QJsonArray& bindings,
                      const std::optional<QStringList>& codes, const QJsonObject& markers) {
    QSet<QString> frameworks;
    for (const auto& row : bindings) {
        const auto obj = row.toObject();
        const auto state = obj.value("state");
        if (!obj.value("selected").toBool() || (state != "starred" && state != "implicit")) continue;
        const auto plugin = folded(obj.value("plugin").toString());
        if (plugin == "scsi-actbfco-main.esp" || plugin == "bfco.esp") frameworks.insert("bfco");
        if (plugin == "attack_mco.esp" || plugin == "attack - mco.esp" || plugin == "attack - mco_dxp.esp")
            frameworks.insert("mco");
    }
    auto sorted = frameworks.values();
    std::sort(sorted.begin(), sorted.end());
    for (const auto& framework : std::as_const(sorted)) {
        const QString opposite = framework == "bfco" ? "mco" : "bfco";
        for (auto key : {"defaultmale.hkx", "defaultfemale.hkx"}) {
            const auto item = markers.value(key).toObject();
            if (item.value(opposite).toInt() && !item.value(framework).toInt())
                ev.finding("pandora_framework_mismatch", key, "Active " + framework.toUpper() +
                           " plugin. Literal " + opposite + "_ markers: " +
                           QString::number(item.value(opposite).toInteger()) + ", " + framework +
                           "_ markers: 0. Recorded selection: " + (codes ? listText(*codes) : QString("None")));
        }
    }
    return QJsonArray::fromStringList(sorted);
}

struct Reference {
    QString path;
    qsizetype speed = 0;
    qint64 count = 0;
};

template<class Callback>
void variants(const QString& name, Callback accept) {
    accept(name);
    auto i = name.lastIndexOf('_');
    if (i > 0 && i + 1 < name.size() &&
        std::all_of(name.cbegin() + i + 1, name.cend(), [](auto c){ return c.isDigit(); }))
        accept(name.left(i));
}

QJsonObject scenes(GeneratorEvidence& ev, const QJsonArray& game) {
    QHash<QString, Reference> refs;
    qint64 count = 0, docs = 0;
    for (const auto& key : std::as_const(ev.files.keys)) {
        if (!key.startsWith(ostimRoot)) continue;
        ++docs;
        const auto file = ev.path(*ev.files.first(key));
        const auto value = ev.json(file, nullptr, true);
        if (value.isNull()) continue;
        const auto speeds = value.toObject().value("speeds");
        if (!value.isObject() || (!speeds.isUndefined() && !speeds.isArray())) {
            ev.issue(file, "Unrecognised OStim scene");
            continue;
        }
        const auto list = speeds.toArray();
        for (qsizetype i = 0; i < list.size(); ++i) {
            const auto name = folded(list.at(i).toObject().value("animation").toString());
            if (name.isEmpty()) {
                ev.issue(file, "Unrecognised animation reference");
                continue;
            }
            auto& ref = refs[name];
            if (!ref.count) ref = {file, i, 0};
            ++ref.count;
            ++count;
        }
    }
    QSet<QString> labels;
    QJsonArray scanned;
    QMap<QString, QSet<QString>> declared;
    if (!refs.isEmpty()) {
        const auto token = [](char c) {
            return (c >= 'a' && c <= 'z') || (c >= '0' && c <= '9') || c == '-' || c == '_';
        };
        for (const auto& item : game) {
            const auto key = item.toObject().value("path").toString();
            if (!key.startsWith(actors + "behaviors/")) continue;
            const auto raw = ev.read(ev.path(*ev.files.first(key)), false, 64 * 1024 * 1024);
            if (!raw) continue;
            scanned.append(key);
            const auto bytes = raw->toLower();
            for (qsizetype i = 0; i < bytes.size();) {
                if (!token(bytes[i])) { ++i; continue; }
                const auto start = i++;
                while (i < bytes.size() && token(bytes[i])) ++i;
                variants(QString::fromLatin1(bytes.constData() + start, i - start),
                         [&](const QString& name){ if (refs.contains(name)) labels.insert(name); });
            }
        }
        static const QRegularExpression tags("<hkcstring>([^<]+)</hkcstring>");
        for (const auto& key : std::as_const(ev.files.keys)) {
            if (!generatorModule(key) || !key.endsWith("/0_master/#0106.txt")) continue;
            const auto text = folded(textInput(ev, ev.path(*ev.files.first(key))));
            auto it = tags.globalMatch(text);
            const auto code = key.section('/', 2, 2);
            while (it.hasNext())
                variants(it.next().captured(1), [&](const QString& name) {
                    if (refs.contains(name)) declared[code].insert(name);
                });
        }
    }
    QJsonObject modules;
    qint64 matched = 0;
    for (const auto& label : std::as_const(labels)) matched += refs.value(label).count;
    for (auto it = declared.cbegin(); it != declared.cend(); ++it) {
        qint64 total = 0, gap = 0;
        QStringList absent;
        for (const auto& name : it.value()) {
            const auto n = refs.value(name).count;
            total += n;
            if (!labels.contains(name)) {
                absent << name;
                gap += n;
            }
        }
        std::sort(absent.begin(), absent.end());
        QJsonArray examples;
        if (!scanned.isEmpty()) {
            for (const auto& name : absent.mid(0, 5)) {
                const auto& ref = refs.constFind(name).value();
                examples.append(QJsonObject{{"animation", name}, {"document", ref.path}, {"speed", ref.speed}});
            }
            if (gap && ev.files.first(activeModules))
                ev.finding("pandora_scene_gap", it.key(), QString("%1 of %2 source-linked references lack literal labels in scanned loose HKX").arg(gap).arg(total));
        }
        modules.insert(it.key(), QJsonObject{{"references", total},
            {"unmatched", scanned.isEmpty() ? QJsonValue() : QJsonValue(gap)}, {"examples", examples}});
    }
    return {{"documents", docs}, {"references", count}, {"unique", refs.size()}, {"scanned", scanned},
            {"matched", scanned.isEmpty() ? QJsonValue() : QJsonValue(matched)},
            {"modules", modules}, {"evidence", "loose-literal-labels"}};
}
}

std::pair<QJsonObject, QJsonObject> behaviors(GeneratorEvidence& ev, const QJsonArray& bindings) {
    QJsonArray game, other;
    QJsonObject templates, modules;
    for (const auto& key : std::as_const(ev.files.keys)) {
        const auto& chain = ev.files.chains.constFind(key).value();
        const auto& src = ev.source(chain.first());
        if (generatorModule(key) && key.endsWith("/info.ini") && key.count('/') == 3)
            modules.insert(key.section('/', 2, 2), src.name);
        if (!key.endsWith(".hkx") || !key.contains("/behaviors/")) continue;
        if (key.startsWith("meshes/")) {
            QJsonArray providers;
            for (auto p : chain) providers.append(ev.source(p).name);
            (key.startsWith("meshes/actors/") ? game : other).append(
                QJsonObject{{"path", key}, {"source", src.name}, {"providers", providers}});
            if (src.kind == "data")
                ev.finding("shared_behavior_output", key, "Loose game Data supplies this behavior across profiles");
        } else if (key.startsWith("pandora_engine/") || key.startsWith("nemesis_engine/"))
            increment(templates, src.name);
    }
    int missing = 0;
    const auto codes = selectedModules(ev);
    const auto previous = history(ev, missing);
    const auto counts = markers(ev);
    const auto detected = frameworks(ev, bindings, codes, counts);
    const auto active = ev.files.first(activeModules);
    const auto listed = ev.files.first(previousOutput);
    if (missing || (!modules.isEmpty() && !active && !listed))
        ev.finding("pandora_output_missing", ev.profile.name, QString("Missing recorded paths: %1. "
                   "Module sources: %2. ActiveMods.json present: %3. PreviousOutput.txt present: %4")
                   .arg(missing).arg(modules.size()).arg(booleanText(active)).arg(booleanText(listed)));
    QJsonValue unselected;
    if (codes) {
        QStringList absent;
        for (const auto& name : modules.keys())
            if (!codes->contains(name)) absent << name;
        unselected = QJsonArray::fromStringList(absent);
        if (!absent.isEmpty())
            ev.finding("pandora_module_unselected", ev.profile.name,
                       "Available modules absent from the recorded selection: " + absent.join(", "));
    }
    return {QJsonObject{{"game", game}, {"otherMeshes", other}, {"templates", templates}},
            QJsonObject{{"codes", QJsonArray::fromStringList(codes.value_or(QStringList()))},
                        {"selectionKnown", codes.has_value()}, {"modules", QJsonArray::fromStringList(modules.keys())},
                        {"moduleSources", modules}, {"markers", counts},
                        {"activeSource", active ? QJsonValue(ev.source(*active).name) : QJsonValue()},
                        {"unselected", unselected}, {"previous", previous}, {"frameworks", detected},
                        {"scenes", scenes(ev, game)}}};
}
}
