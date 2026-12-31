#include "research_api.h"
#include "local_input.h"
#include "text.h"
#include <QFileInfo>

namespace bridge {
namespace {
[[noreturn]] void bad(const QString& reason) { throw std::invalid_argument(reason.toStdString()); }

QString normalize(QString value) { return research::folded(value.replace('\\', '/')); }

void collect(const QJsonValue& node, QStringList& parts) {
    if (node.isObject()) {
        const auto object = node.toObject();
        static const QSet<QString> checksumKeys{"crc32", "expectedOriginal", "actualOriginal",
                                                "expectedPatched", "actualPatched", "actualWinner"};
        for (auto it = object.begin(); it != object.end(); ++it) {
            if (checksumKeys.contains(it.key())) {
                const auto hex = crcLabel(it.value());
                if (!hex.isEmpty()) parts.append(hex);
            }
            collect(it.value(), parts);
        }
    } else if (node.isArray()) {
        for (const auto& item : node.toArray()) collect(item, parts);
    } else if (node.isBool()) parts.append(node.toBool() ? "True" : "False");
    else if (!node.isNull()) parts.append(node.toVariant().toString());
}

bool decimal(QStringView text) {
    return !text.isEmpty() && std::all_of(text.cbegin(), text.cend(), [](QChar c) { return c >= '0' && c <= '9'; });
}

QJsonValue lookup(QJsonValue node, const QString& pointer) {
    if (!pointer.startsWith('/')) bad("Expected select=summary or a JSON Pointer into the result");
    for (auto name : pointer.mid(1).split('/')) {
        if (QString(name).remove("~0").remove("~1").contains('~')) bad("Invalid JSON Pointer escape");
        name.replace("~1", "/").replace("~0", "~");
        if (node.isObject() && node.toObject().contains(name)) node = node.toObject().value(name);
        else {
            bool ok = false;
            const auto index = name.toLongLong(&ok);
            const auto list = node.toArray();
            if (!ok || index < 0 || index >= list.size() || QString::number(index) != name)
                bad("Unknown Research result field");
            node = list.at(index);
        }
    }
    return node;
}

QJsonObject summary(const QString& mode, const QJsonObject& result) {
    // JSON object order is irrelevant on the wire. The "fields" array is
    // ordered, so preserve the published field order even though Qt sorts keys.
    static const QMap<QString, QString> fields{
        {"compatibility", "schema game recommendations source liveVerified readComplete projectionIssues profiles"},
        {"saved", "schema source atomic paths iniSha256 game selectedProfile autotestVersion profiles complete profileFilter"},
        {"project", "schema source view atomic archiveMembers complete issues alternativesComplete alternativeIssues sources physicalFiles profiles"},
        {"downloads", "schema source liveVerified game paths profiles complete issues archives incompleteIdentities identicalArchives"},
        {"observe", "schema source atomic events snapshot activationDifferences files verification complete"},
        {"generators", "schema profile atomic complete readComplete issues documents alternativeIssues alternativesComplete settings "
                       "layers inactiveLayers pluginBindings behaviors pandora bodyslide pg findings source archiveMembers"}
    };
    QStringList keys;
    for (const auto& name : fields.value(mode).split(' ')) if (result.contains(name)) keys.append(name);
    QJsonObject counts;
    for (auto i = result.begin(); i != result.end(); ++i) {
        if (!keys.contains(i.key())) keys.append(i.key());
        if (i.value().isArray()) counts.insert(i.key(), i.value().toArray().size());
    }
    QJsonObject out{{"schema", result.value("schema")}, {"fields", QJsonArray::fromStringList(keys)}, {"counts", counts}};
    if (mode == "compatibility") {
        QJsonArray profiles;
        for (const auto& row : result.value("profiles").toArray()) {
            const auto profile = row.toObject();
            profiles.append(QJsonObject{{"profile", profile.value("profile")}, {"counts", profile.value("counts")}});
        }
        out.insert("readComplete", result.value("readComplete"));
        out.insert("profiles", profiles);
    }
    return out;
}
}

QString crcLabel(const QJsonValue& number) {
    const auto crc = number.toInteger(-1);
    if (crc < 0 || crc > 0xffffffffLL) return {};
    return QString::number(crc, 16).rightJustified(8, '0').toUpper();
}

QJsonArray findingModels(const QJsonObject& finding, const QJsonObject& profile) {
    const auto index = finding.value("pgManifest").toInteger(-1);
    if (index < 0) return {};
    const auto manifests = profile.value("generators").toObject().value("pg").toObject().value("manifests").toArray();
    if (index >= manifests.size()) return {};
    const auto rows = manifests.at(index).toObject().value("differences").toArray();
    QJsonArray models;
    for (const auto& value : finding.value("modelIndices").toArray()) {
        const auto position = value.toInteger(-1);
        if (position < 0 || position >= rows.size() || !rows.at(position).isObject()) return {};
        models.append(rows.at(position));
    }
    return models;
}

QJsonArray matching(const QJsonArray& rows, const QString& level, const QString& text,
                    const QJsonObject& profile, QHash<qsizetype, QString>* cache) {
    static const QSet<QString> levels{"error", "risk", "review", "gap"};
    if (!level.isEmpty() && !levels.contains(level)) bad("Expected a compatibility finding level");
    const auto query = normalize(text.trimmed());
    QJsonArray indexes;
    for (qsizetype i = 0; i < rows.size(); ++i) {
        const auto row = rows.at(i);
        if (!level.isEmpty() && row.toObject().value("level") != level) continue;
        if (!query.isEmpty()) {
            QString contents;
            if (cache && cache->contains(i)) contents = cache->value(i);
            else {
                QStringList parts;
                collect(row, parts);
                if (!profile.isEmpty()) collect(findingModels(row.toObject(), profile), parts);
                contents = normalize(parts.join('\n'));
                if (cache) cache->insert(i, contents);
            }
            if (!contents.contains(query)) continue;
        }
        indexes.append(i);
    }
    return indexes;
}

QJsonObject selectReport(QJsonObject job, const QJsonObject& args) {
    const auto mode = job.value("mode").toString();
    const auto result = job.take("result").toObject();
    const auto pointer = args.value("select").toString();
    const bool filtering = args.contains("level") || args.contains("q");
    const bool paging = args.contains("offset") || args.contains("limit");
    QJsonObject profile;
    if (filtering) {
        const auto parts = pointer.split('/');
        const bool scoped = mode == "compatibility" && parts.size() >= 4 && parts.first().isEmpty() &&
                            parts.at(1) == "profiles" && decimal(parts.at(2));
        if (scoped && parts.size() == 4 && parts.at(3) == "findings") {
            profile = lookup(result, "/profiles/" + parts.at(2)).toObject();
            if (args.contains("level") && args.value("level").toString().isEmpty())
                bad("Expected a compatibility finding level");
        } else {
            const bool nested = scoped && parts.at(3) == "generators";
            const int pos = nested ? 4 : 1;
            if (args.contains("level") || (!nested && mode != "generators") || parts.size() != pos + 4 ||
                !parts.first().isEmpty() || parts.at(pos) != "pg" || parts.at(pos+1) != "manifests" ||
                !decimal(parts.at(pos+2)) || parts.at(pos+3) != "differences")
                bad("Filter compatibility findings or search ParallaxGen differences with q");
        }
    }
    if (pointer == "summary" && !paging) {
        job.insert("summary", summary(mode, result));
        return job;
    }
    auto value = lookup(result, pointer);
    if (filtering || paging) {
        bool a, b;
        const auto offset = args.value("offset").toString("0").toLongLong(&a);
        const auto limit = args.value("limit").toString("100").toLongLong(&b);
        if (!a || !b || offset < 0 || limit < 1 || !value.isArray())
            bad("Paging requires an array, offset >= 0 and limit >= 1");
        const auto rows = value.toArray();
        QJsonArray indices, selected, page;
        if (filtering) {
            indices = matching(rows, args.value("level").toString(), args.value("q").toString(), profile);
            job.insert("unfilteredTotal", rows.size());
        }
        const auto total = filtering ? indices.size() : rows.size();
        for (auto i = offset; i < total && i - offset < limit; ++i) {
            const auto position = filtering ? indices.at(i).toInteger() : i;
            page.append(rows.at(position));
            if (filtering) selected.append(position);
        }
        if (filtering) job.insert("sourceIndices", selected);
        job.insert("total", total);
        job.insert("offset", offset);
        value = page;
    }
    job.insert("select", pointer);
    job.insert("result", value);
    return job;
}

QStringList requestedPaths(const QJsonArray& paths, const Catalog& catalog, int limit) {
    if (limit <= 0) bad(catalog("err.vfsVerifyDisabled"));
    if (paths.isEmpty() || paths.size() > limit) bad(catalog("err.vfsVerifyPaths", {{"limit", QString::number(limit)}}));
    QStringList names;
    for (const auto& value : paths) {
        const auto path = value.toString().replace('\\', '/');
        if (path.toUtf8().size() > 1024 || !research::validMember(path))
            bad(catalog("err.vfsVerifyPath", {{"index", QString::number(names.size())}}));
        names.append(path);
    }
    return names;
}

void validateResearch(const QJsonObject& body, const Catalog& catalog) {
    const auto mode = body.value("mode").toString();
    static const QMap<QString, QSet<QString>> extra{
        {"saved", {}}, {"project", {"paths", "view", "savedId"}}, {"observe", {"paths", "pins", "savedId"}},
        {"generators", {"savedId"}}, {"compatibility", {"savedId"}}, {"downloads", {"archives", "savedId"}}
    };
    if (!extra.contains(mode)) bad("Expected mode saved, project, observe, generators, compatibility, downloads");
    const QSet<QString> allowed = QSet<QString>{"expectedInstance", "expectedProfile", "expectedServerBootId",
                                               "mode", "profile"} + extra.value(mode);
    for (const auto& name : body.keys()) if (!allowed.contains(name)) bad("Unexpected Research field");
    if (body.contains("profile")) {
        const auto name = body.value("profile").toString();
        if (name.trimmed().isEmpty()) bad(catalog("err.needName"));
        if (name != name.trimmed() || !research::validPart(name)) bad(catalog("err.badName", {{"name", name}}));
    }
    if (body.contains("archives")) {
        const auto names = body.value("archives").toArray();
        const auto message = "Expected 1 to 256 distinct ZIP, 7z or RAR filenames from Downloads";
        if (names.isEmpty() || names.size() > 256) bad(message);
        QSet<QString> seen;
        for (const auto& entry : names) {
            const auto name = entry.toString(), key = research::folded(name);
            const auto suffix = QFileInfo(name).suffix().toLower();
            if (!research::validPart(name) || seen.contains(key) || name.size() <= suffix.size() + 1 ||
                (suffix != "zip" && suffix != "7z" && suffix != "rar")) bad(message);
            seen.insert(key);
        }
    }
    const auto view = body.value("view");
    if (!view.isUndefined() && view != "physical" && view != "vfs") bad("Expected view physical or vfs");
    if (body.contains("pins") && body.contains("paths")) bad("Select paths or pins");
    if (body.contains("pins")) {
        const auto pins = body.value("pins");
        if (!pins.isArray()) bad("Expected an array of pins");
        QJsonArray paths;
        for (const auto& pin : pins.toArray()) {
            if (!pin.isObject()) bad("Expected an array of pins");
            paths.append(pin.toObject().value("path"));
        }
        requestedPaths(paths, catalog);
    }
    if (body.contains("paths")) {
        const auto paths = requestedPaths(body.value("paths").toArray(), catalog);
        if (mode == "project")
            for (const auto& path : paths)
                if (!path.startsWith("Data/") && (view == "vfs" || !path.startsWith("Root/")))
                    bad("Use Data/... for VFS or Data/... and Root/... for physical projection");
    }
}
}
