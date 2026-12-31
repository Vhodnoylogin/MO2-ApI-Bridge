#include "inspection.h"
#include "xml_input.h"
#include <QJsonDocument>
#include <QRegularExpression>

namespace research::compat {
namespace {
constexpr auto oar = "/animations/openanimationreplacer/";
constexpr auto dsd = "skse/plugins/dynamicstringdistributor/";
constexpr auto seasons = "skse/plugins/po3_seasonsofskyrim.ini";
constexpr auto obody = "skse/plugins/obody_presetdistributionconfig.json";

QString libraryKey(QString name) {
    static const QRegularExpression symbols("[^a-z0-9]+");
    name = name.toLower();
    if (name.endsWith(".dll")) name.chop(4);
    return name.remove(symbols);
}

bool truth(const QJsonValue& value) {
    switch (value.type()) {
    case QJsonValue::Bool: return value.toBool();
    case QJsonValue::Double: return value.toDouble() != 0.0;
    case QJsonValue::String: return !value.toString().isEmpty();
    case QJsonValue::Object: return !value.toObject().isEmpty();
    case QJsonValue::Array: return !value.toArray().isEmpty();
    default: return false;
    }
}

template<class Callback>
void nodes(const QJsonValue& value, const Callback& visit, const QString& path = "$", int depth = 0) {
    if (depth > 512) fail("nested configuration");
    if (value.isObject()) {
        const auto node = value.toObject();
        if (truth(node.value("disabled"))) return;
        visit(path, node);
        for (auto i = node.begin(); i != node.end(); ++i) {
            if (i.value().isObject() || i.value().isArray()) nodes(i.value(), visit, path + '.' + i.key(), depth + 1);
        }
    } else if (value.isArray()) {
        qsizetype i = 0;
        for (const auto& item : value.toArray()) nodes(item, visit, path + '[' + QString::number(i++) + ']', depth + 1);
    }
}

QJsonValue json(Bytes data) {
    QJsonParseError error;
    const auto doc = QJsonDocument::fromJson(data.toByteArray(), &error);
    if (doc.isNull()) fail(error.errorString() + " at byte " + QString::number(error.offset));
    return doc.isArray() ? QJsonValue(doc.array()) : QJsonValue(doc.object());
}

QJsonObject settings(Bytes data) {
    const auto source = utf8(data);
    if (!source) fail("invalid UTF-8 in seasonal settings");
    QJsonObject fields;
    QString section;
    for (const auto& raw : source->split('\n')) {
        const auto line = raw.section(';', 0, 0).trimmed();
        if (line.startsWith('[') && line.endsWith(']')) section = line.mid(1, line.size() - 2).toLower();
        else if (auto pos = line.indexOf('='); pos >= 0)
            fields.insert(section + '/' + line.left(pos).trimmed().toLower(), line.mid(pos + 1).trimmed());
    }
    return fields;
}

void checkSeasons(Assets& assets, const QList<Provider>& files) {
    const auto top = assets.read("seasons", files.first(), settings);
    for (const auto& file : files.mid(1)) {
        const auto old = assets.read("seasons", file, settings);
        if (!top || !old) continue;
        auto keys = top->keys();
        keys.append(old->keys());
        keys.removeDuplicates();
        QJsonObject fields;
        for (const auto& key : std::as_const(keys)) {
            if (top->value(key) == old->value(key)) continue;
            fields.insert(key, QJsonObject{{"current", top->contains(key) ? top->value(key) : QJsonValue()},
                                           {"lower", old->contains(key) ? old->value(key) : QJsonValue()}});
        }
        if (!fields.isEmpty())
            assets.findings.add("review", "season_settings_differ", seasons, {{"winner", assets.source(files.first())},
                {"lower", assets.source(file)}, {"fields", fields}, {"count", fields.size()}});
    }
}

QList<qsizetype> translations(Bytes data) {
    static const QRegularExpression invalid(R"((?:[РС][^\s]){4}|(?:[ÐÑ][^\s]){3})", QRegularExpression::UseUnicodePropertiesOption);
    const auto doc = json(QString::fromUtf8(data).toUtf8());
    const auto rows = doc.isArray() ? doc.toArray() : QJsonArray{doc};
    QList<qsizetype> result;
    for (qsizetype i = 0; i < rows.size(); ++i) {
        const auto value = rows.at(i).toObject().value("string").toString();
        if (value.contains(QChar::ReplacementCharacter) || invalid.match(value).hasMatch()) result.append(i);
    }
    return result;
}

QString physics(Bytes data) {
    if (xmlDeclarations(data.toByteArray())) fail("external XML declarations unsupported");
    QXmlStreamReader parser(xmlInput(data.toByteArray()));
    while (!parser.atEnd())
        if (parser.readNext() == QXmlStreamReader::DTD) fail("external XML declarations unsupported");
    return parser.hasError() ? xmlError(parser, data) : QString{};
}

struct Group {
    qsizetype count = 0;
    QSet<QString> files;
    QJsonArray examples;
    QJsonObject conditions;
};

class Configurations {
    Assets& assets;
    const Forms& forms;
    QSet<QString> dlls;
    QHash<QString, int> animations;
    QMap<std::pair<QString, QString>, Group> groups;
    QJsonObject summary;
    void issue(const QString& code, const QString& subject, const QString& path, QJsonObject detail) {
        auto& group = groups[{code, subject}];
        group.files.insert(path);
        if (detail.contains("condition")) increment(group.conditions, detail.value("condition").toString());
        if (++group.count <= 12) {
            detail.insert("path", path);
            group.examples.append(detail);
        }
    }
    void animation(const QString& path, const QString& folder) {
        increment(summary, "animationConfigs");
        const auto doc = assets.extract(path, "oar", json);
        if (!doc) return;
        try {
            nodes(*doc, [&](const QString& loc, const QJsonObject& node) {
                const auto required = node.value("requiredPlugin").toString();
                const auto condition = node.value("condition");
                if (!required.isEmpty() && condition.isString()) {
                    increment(summary, "enabledConditions");
                    const auto key = libraryKey(required);
                    if (!dlls.contains(key))
                        issue("oar_extension_unresolved", required, path, {{"condition", condition}, {"location", loc},
                            {"animations", animations.value(folder)}, {"negated", truth(node.value("negated"))}});
                    else if (key.endsWith("iedconditionextensions") && !dlls.contains("immersiveequipmentdisplays") &&
                             !dlls.contains("immersiveequipmentdisplaysvr") && !dlls.contains("ied") && !dlls.contains("iedvr"))
                        issue("oar_secondary_dependency", "Immersive Equipment Displays", path,
                              {{"condition", condition}, {"extension", required}, {"location", loc}});
                }
                if (!node.value("path").isString() || !node.value("variants").isArray()) return;
                auto prefix = node.value("path").toString();
                while (prefix.endsWith('/') || prefix.endsWith('\\')) prefix.chop(1);
                const auto variants = node.value("variants").toArray();
                for (qsizetype i = 0; i < variants.size(); ++i) {
                    const auto item = variants.at(i).toObject();
                    const auto filename = item.value("filename").toString();
                    if (truth(item.value("disabled")) || filename.isEmpty()) continue;
                    increment(summary, "enabledVariants");
                    const auto target = normalized(prefix + '/' + filename);
                    if (!assets.contains(target))
                        issue("oar_variant_missing", assets.source(assets.winner(path)), path, {{"target", target},
                              {"project", node.contains("projectName") ? node.value("projectName") : QJsonValue()},
                              {"location", loc + ".variants[" + QString::number(i) + ']'}});
                }
            });
        } catch (const std::runtime_error& e) { assets.limits[{"oar", QString::fromUtf8(e.what())}].insert(path); }
    }
    void wind(const QString& path) {
        static const QRegularExpression formId(R"(^\s*(?:0x)?([0-9a-f]{1,8})\s*~\s*([^/\\~]+\.es[plm])\s*$)",
                                               QRegularExpression::CaseInsensitiveOption);
        increment(summary, "windConfigs");
        const auto doc = assets.extract(path, "wind", json);
        if (!doc) return;
        nodes(*doc, [&](const QString& loc, const QJsonObject& node) {
            const auto match = formId.match(node.value("FormID").toString());
            if (!match.hasMatch()) return;
            const auto name = folded(match.captured(2));
            const auto status = forms.order.active.contains(name) ?
                forms.status({name, match.captured(1).toUInt(nullptr, 16)}) : "inactive";
            if (status != "present" && status != "engine")
                issue("wind_target_unresolved", name, path,
                      {{"form", match.captured(1)}, {"status", status}, {"location", loc}});
        });
    }
public:
    Configurations(Assets& input, const Forms& records) : assets(input), forms(records) {
        for (const auto& name : std::as_const(assets.dlls)) dlls.insert(libraryKey(name.section('/', -1)));
        for (const auto& key : std::as_const(assets.animations))
            for (auto folder = key.section('/', 0, -2); folder.contains(oar); folder = folder.section('/', 0, -2))
                ++animations[folder];
    }
    QJsonObject inspect() {
        for (const auto& path : std::as_const(assets.configs)) {
            const auto providers = assets.files.chains.value(path);
            const auto& source = assets.source(providers.first());
            if (path == seasons && providers.size() > 1) checkSeasons(assets, providers);
            else if (path == obody && providers.size() > 1) {
                QJsonArray names;
                for (const auto& lower : providers.mid(1)) names.append(assets.source(lower));
                assets.findings.add("review", "preset_distribution_shadowed", path, {{"winner", source}, {"alternatives", names}});
            } else if (path.contains(oar) && (path.endsWith("/config.json") || path.endsWith("/user.json"))) {
                const auto folder = path.section('/', 0, -2);
                if (path.endsWith("/config.json") && assets.files.first(folder + "/user.json")) continue;
                animation(path, folder);
            } else if (path.startsWith(dsd) && path.endsWith(".json")) {
                const auto plugin = path.mid(qstrlen(dsd)).section('/', 0, 0);
                if (!forms.order.active.contains(plugin)) continue;
                increment(summary, "translations");
                if (const auto rows = assets.extract(path, "translation", translations, 32 << 20))
                    for (const auto i : *rows) issue("translation_encoding", plugin, path, {{"index", i}});
            } else if (path.startsWith("skse/plugins/dynamicwind/trees/") && path.endsWith(".json")) wind(path);
            else if (path.endsWith(".xml") && (path.startsWith("meshes/") || path.startsWith("skse/plugins/hdtphysicsextensions/") ||
                     path.startsWith("skse/plugins/hdtskinnedmeshconfigs/"))) {
                increment(summary, "physicsXmlCandidates");
                const auto error = assets.extract(path, "xml", physics);
                if (error && !error->isEmpty()) issue("xml_not_well_formed", source, path, {{"reason", *error}});
            }
        }
        for (auto i = groups.cbegin(); i != groups.cend(); ++i) {
            const auto& [code, subject] = i.key();
            const bool risk = code == "oar_variant_missing" || code == "xml_not_well_formed";
            assets.findings.add(risk ? "risk" : "review", code, subject,
                {{"count", i->count}, {"files", strings(sorted(i->files))}, {"examples", i->examples}, {"conditions", i->conditions}});
        }
        return summary;
    }
};
}
QJsonObject configurations(Assets& assets, const Forms& forms) { return Configurations(assets, forms).inspect(); }
}
