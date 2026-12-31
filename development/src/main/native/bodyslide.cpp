#include "generator_inputs.h"
#include "observation.h"
#include <QRegularExpression>
#include <QXmlStreamReader>
#include <algorithm>
#include <stdexcept>

namespace research {
namespace {
struct Slider {
    QString folder, file, weights;
};
struct Choice { QString path, name; };
struct Document {
    QList<Slider> sliders;
    QList<Choice> choices;
    QJsonObject config{{"targetGame", QJsonValue::Null}, {"gameDataPath", QJsonValue::Null},
                       {"outputDataPath", QJsonValue::Null}};
};

QString declaration(QString value) {
    if (value.isNull()) throw std::runtime_error("Missing declaration path");
    static const QRegularExpression separators(R"([/\\]+)");
    return folded(proof::dataPath(value.replace(separators, "/")));
}

QStringList outputs(const Document& doc) {
    QSet<QString> names;
    for (const auto& slider : doc.sliders) {
        auto folder = slider.folder.trimmed();
        if (folder.isEmpty() || slider.file.isEmpty()) continue;
        while (folder.endsWith('/') || folder.endsWith('\\')) folder.chop(1);
        auto stem = declaration(folder) + '/' + declaration(slider.file.trimmed());
        if (stem.endsWith(".nif")) stem.chop(4);
        if (slider.weights == "true" || slider.weights == "1") {
            names.insert(stem + "_0.nif");
            names.insert(stem + "_1.nif");
        } else if (slider.weights == "false" || slider.weights == "0") {
            names.insert(stem + ".nif");
        } else throw std::runtime_error("Unknown GenWeights");
    }
    auto result = names.values();
    std::sort(result.begin(), result.end());
    return result;
}

std::optional<Document> xml(GeneratorEvidence& ev, const QString& path, bool alternative) {
    const auto raw = ev.read(path, false, 16 * 1024 * 1024, alternative);
    if (!raw) return {};
    const auto reject = [&](const QString& reason) -> std::optional<Document> {
        ev.issue(path, reason, "invalid", alternative);
        if (!alternative) ev.finding("bodyslide_invalid_xml", path, reason);
        return {};
    };
    if (QByteArray(*raw).replace("\0", 1, "", 0).toUpper().contains("<!DOCTYPE"))
        return reject("DTD is not allowed");
    QXmlStreamReader parser(*raw);
    Document doc;
    int depth = 0;
    QList<std::pair<int, qsizetype>> stack;
    while (!parser.atEnd()) {
        const auto event = parser.readNext();
        if (event == QXmlStreamReader::DTD) return reject("DTD is not allowed");
        if (event == QXmlStreamReader::EndElement) {
            if (!stack.isEmpty() && stack.last().first == depth) stack.removeLast();
            --depth;
        }
        if (event != QXmlStreamReader::StartElement) continue;
        ++depth;
        if (!parser.namespaceUri().isEmpty()) continue;
        const auto tag = parser.name().toString();
        if (tag == "SliderSet") {
            stack.emplaceBack(depth, doc.sliders.size());
            doc.sliders.append(Slider{});
        } else if (tag == "OutputChoice") {
            const auto attrs = parser.attributes();
            doc.choices.append(Choice{attrs.value("path").toString(), attrs.value("choice").toString()});
        } else if (!stack.isEmpty() && depth == stack.last().first + 1 &&
                   (tag == "OutputPath" || tag == "OutputFile")) {
            auto& row = doc.sliders[stack.last().second];
            const auto attrs = parser.attributes();
            const auto text = parser.readElementText(QXmlStreamReader::SkipChildElements);
            if (tag == "OutputPath" && row.folder.isNull()) row.folder = text;
            if (tag == "OutputFile" && row.weights.isNull()) {
                row.file = text;
                row.weights = attrs.hasAttribute("GenWeights") ? folded(attrs.value("GenWeights").toString()) : "false";
            }
            --depth;
        } else if (depth == 2 && (tag == "TargetGame" || tag == "GameDataPath" || tag == "OutputDataPath")) {
            const auto key = tag.at(0).toLower() + tag.mid(1);
            const auto text = parser.readElementText(QXmlStreamReader::SkipChildElements);
            if (doc.config.value(key).isNull()) doc.config.insert(key, text);
            --depth;
        }
    }
    if (parser.hasError()) {
        const auto column = qMax<qint64>(0, parser.columnNumber() - 1);
        const auto label = parser.error() == QXmlStreamReader::NotWellFormedError ?
            QString("not well-formed (invalid token)") : parser.errorString();
        return reject(label + QString(": line %1, column %2").arg(parser.lineNumber()).arg(column));
    }
    return doc;
}

struct Selection {
    QStringList order;
    QJsonObject positions;
};
}

QJsonObject bodySlide(GeneratorEvidence& ev, const QJsonObject& settings) {
    QJsonObject paths;
    QJsonArray programs, configs, projects, choices, conflicts, targets;
    bool active = false, configured = false;
    for (const ProviderMap* group : {&ev.files, &ev.inactive}) {
        for (const auto& key : group->keys) {
            if (!key.startsWith(bodySlideRoot) || !(key.endsWith(".osp") || key.endsWith(".exe") ||
                    key.endsWith("/config.xml"))) continue;
            const auto& chain = group->chains.constFind(key).value();
            for (const auto& p : chain) {
                const bool selected = group == &ev.files && &p == &chain.first();
                const auto& source = ev.source(p).name;
                const auto path = ev.path(p);
                QJsonObject info{{"source", source}, {"path", path}, {"enabled", ev.layer(p).value("enabled")},
                                 {"selected", selected}};
                if (key.endsWith(".exe")) {
                    programs.append(info);
                    active |= selected;
                    continue;
                }
                const auto doc = xml(ev, path, !selected);
                if (!doc) continue;
                if (key.endsWith("/config.xml")) {
                    for (auto it = doc->config.constBegin(); it != doc->config.constEnd(); ++it)
                        info.insert(it.key(), it.value());
                    const auto target = info.value("targetGame").toString();
                    configured |= selected && !target.isEmpty() && target != "-1" &&
                                  !info.value("gameDataPath").toString().isEmpty();
                    configs.append(info);
                    continue;
                }
                try {
                    const auto names = outputs(*doc);
                    info.insert("outputs", QJsonArray::fromStringList(names));
                    projects.append(info);
                    for (const auto& name : names) {
                        auto sources = paths.value(name).toArray();
                        if (!sources.contains(source)) sources.append(source);
                        paths.insert(name, sources);
                    }
                } catch (const std::exception& e) { ev.issue(path, QString::fromUtf8(e.what()), "invalid", !selected); }
            }
        }
    }
    QHash<QString, Selection> selections;
    QStringList order;
    if (const auto p = ev.files.first(QString(bodySlideRoot) + "buildselection.xml")) {
        const auto path = ev.path(*p);
        if (const auto doc = xml(ev, path, false)) {
            int position = 0;
            for (const auto& choice : doc->choices) {
                ++position;
                try {
                    const auto key = declaration(choice.path);
                    if (choice.name.isEmpty()) throw std::runtime_error("Missing OutputChoice choice");
                    choices.append(QJsonObject{{"path", key}, {"raw", choice.path}, {"choice", choice.name},
                                               {"source", ev.source(*p).name}, {"position", position}});
                    auto& selection = selections[key];
                    if (selection.order.isEmpty()) order << key;
                    auto offsets = selection.positions.value(choice.name).toArray();
                    if (offsets.isEmpty()) selection.order << choice.name;
                    offsets.append(position);
                    selection.positions.insert(choice.name, offsets);
                } catch (const std::exception& e) { ev.issue(path, QString::fromUtf8(e.what())); }
            }
        }
        for (const auto& key : std::as_const(order)) {
            const auto& selection = selections.constFind(key).value();
            if (selection.order.size() <= 1) continue;
            conflicts.append(QJsonObject{{"path", key}, {"document", path}, {"options", selection.positions}});
            ev.finding("bodyslide_choice_conflict", key, "Multiple declared choices: " + selection.order.join(" | "));
        }
    }
    const auto names = settings.value("bodySlidePrograms");
    if (!programs.isEmpty() && (!active || !configured || names.toArray().isEmpty())) {
        QStringList titles;
        const auto values = names.toArray();
        for (const auto& value : values) titles << value.toString();
        ev.finding("bodyslide_unconfigured", "BodySlide", "Visible executable: " + booleanText(active) +
                   ". Active data path configured: " + booleanText(configured) +
                   ". Registered tools: " + (names.isNull() ? QString("None") : listText(titles)));
    }
    const auto allTargets = settings.value("targets").toArray();
    for (const auto& item : allTargets)
        if (folded(item.toObject().value("tool").toString()).contains("bodyslide")) targets.append(item);
    return {{"programs", programs}, {"configs", configs}, {"choices", choices}, {"projects", projects},
            {"uniqueChoices", selections.size()}, {"choiceConflicts", conflicts}, {"outputs", paths}, {"targets", targets}};
}
}
