#include "downloads.h"
#include "profile_layers.h"
#include "saved_profiles.h"
#include "text.h"
#include <QRegularExpression>
#include <algorithm>
#include <stdexcept>

namespace research {
namespace {
using Fields = QHash<QString, QString>;
using Ids = QList<std::pair<qint64, qint64>>;
using KeySet = QSet<QString>;

QJsonValue nullable(const QString& word) {
    if (word.isNull()) return QJsonValue::Null;
    return word;
}
QJsonValue nullable(qint64 id) {
    if (!id) return QJsonValue::Null;
    return id;
}
qint64 identifier(const QString& value) {
    if (value.isEmpty() || value.size() > 10) return 0;
    for (const auto c : value) if (c < '0' || c > '9') return 0;
    return value.toLongLong();
}

struct Metadata {
    QString digest;
    Fields fields;
    Ids pairs;
    QString identity = "absent";
    bool readable = true;

    void parsePairs(const Fields& values) {
        if (values.isEmpty() || (values.size() == 1 && values.value("size") == "0")) return;
        identity = "incomplete";
        const auto count = identifier(values.value("size"));
        if (!count || values.size() != 2 * count + 1) return;
        Ids result;
        for (qint64 n = 1; n <= count; ++n) {
            const auto prefix = QString::number(n) + '\\';
            const auto mod = identifier(values.value(prefix + "modid"));
            const auto file = identifier(values.value(prefix + "fileid"));
            if (!mod || !file) return;
            result.emplaceBack(mod, file);
        }
        pairs = std::move(result);
        identity = "recorded";
    }

    // Keys are case sensitive. Do not export arbitrary settings, notes or URLs.
    void parse(const QByteArray& raw, bool mod, bool packageOnly = false) {
        static const KeySet common{"gameName", "version", "repository"};
        static const KeySet installed{"modid", "installationFile"};
        static const KeySet downloads{"modID", "fileID", "installed", "uninstalled", "paused", "removed"};
        static const QRegularExpression pair(QStringLiteral(R"(^[1-9][0-9]*\\(?:modid|fileid)$)"));
        static const QRegularExpression breaks(QStringLiteral("[\\n\\r\\v\\f\\x{1c}-\\x{1e}\\x{85}\\x{2028}\\x{2029}]"));
        QString section = "general";
        Fields values;
        const auto lines = QString::fromUtf8(raw).split(breaks);
        for (const auto& line : lines) {
            if (line.startsWith('[')) {
                auto group = folded(line.trimmed());
                section = group.mid(1, qMax<qsizetype>(0, group.size() - 2));
                continue;
            }
            const auto split = line.indexOf('=');
            if (split < 0) continue;
            const auto key = line.left(split);
            auto value = line.mid(split + 1).trimmed();
            const bool wanted = packageOnly ? key == "version" || installed.contains(key)
                                            : common.contains(key) || (mod ? installed : downloads).contains(key);
            if (section == "general" && wanted) {
                qsizetype begin = 0, end = value.size();
                while (begin < end && value[begin] == '"') ++begin;
                while (begin < end && value[end - 1] == '"') --end;
                fields.insert(key, begin == end ? QStringLiteral("") : value.sliced(begin, end - begin));
            } else if (!packageOnly && mod && section == "installedfiles" && (key == "size" || pair.match(key).hasMatch())) {
                values.insert(key, value);
            }
        }
        if (packageOnly) return;
        for (const auto& value : std::as_const(fields))
            if (value.contains(QChar::ReplacementCharacter)) throw std::runtime_error("Invalid metadata text");
        if (mod) parsePairs(values);
        digest = sha256(raw);
    }
};

Metadata metadata(PinnedInputs& pins, const QString& path, bool mod, QJsonArray& issues) {
    Metadata result;
    try {
        const auto raw = pins.read(path, 2 << 20);
        if (raw) result.parse(*raw, mod);
    } catch (const std::runtime_error&) {
        issues.append(QJsonObject{{"path", path}, {"reason", "metadata-unreadable"}});
        result = {};
        result.readable = false;
    }
    return result;
}

struct Archive {
    QString name;
    FileStamp stamp;
    bool operator==(const Archive&) const = default;
};
bool isArchive(const QString& name) {
    const auto dot = name.lastIndexOf('.');
    return dot > 0 && (name.endsWith(".zip") || name.endsWith(".7z") || name.endsWith(".rar"));
}
struct Selection {
    QStringList order;
    QHash<QString, QString> names;
    explicit Selection(const QJsonValue& files) {
        if (files.isUndefined()) return;
        const auto rows = files.toArray();
        if (rows.isEmpty() || rows.size() > 256) throw std::runtime_error("Expected 1 to 256 archive names");
        for (const auto& row : rows) {
            const auto name = row.toString(), key = folded(name);
            if (!validPart(name) || !isArchive(key) || names.contains(key))
                throw std::runtime_error("Expected distinct ZIP, 7z or RAR filenames from Downloads");
            order.append(key);
            names.insert(key, name);
        }
    }
};
QHash<QString, Archive> inventory(const LocalFolder& folder, const Selection& select) {
    QHash<QString, Archive> files;
    const auto entries = folder.entries();
    for (const auto& entry : entries) {
        const auto key = folded(entry.name);
        if (!isArchive(key) || (!select.names.isEmpty() && !select.names.contains(key))) continue;
        if (files.contains(key)) throw std::runtime_error("Ambiguous archive filename");
        files.insert(key, Archive{entry.name, folder.stamp(entry.name)});
    }
    return files;
}

QJsonObject sharedFields(const Metadata& meta) {
    QJsonObject result;
    for (const auto key : {"gameName", "version", "repository"}) result.insert(key, nullable(meta.fields.value(key)));
    return result;
}

struct Mod {
    QJsonObject details;
    QString archive;
    qint64 id;
    Ids pairs;
    QString evidence(const QString& key, const QJsonObject& row, qint64 mod, qint64 file) const {
        const bool named = archive == key, match = pairs.contains({mod, file});
        for (const auto field : {"gameName", "repository"}) {
            const auto a = row.value(field).toString(), b = details.value(field).toString();
            if (!a.isEmpty() && !b.isEmpty() && folded(a) != folded(b))
                return named || match ? QStringLiteral("conflict") : QString{};
        }
        if (named && !match && ((mod && file && !pairs.isEmpty()) || (mod && id && mod != id)))
            return "conflict";
        if (named) return match ? "nameAndIds" : "nameOnly";
        return match ? "idsOnly" : "sameMod";
    }
};

class Associations {
    QList<Mod> mods;
    QHash<QString, QSet<qsizetype>> byName;
    QHash<qint64, QSet<qsizetype>> byId;
public:
    QJsonArray incomplete;
    QStringList profiles;
    Associations(const QJsonObject& saved, const LocalFolder& root, const InstalledMods& installed,
                 PinnedInputs& pins, QJsonArray& issues) {
        QHash<QString, QJsonObject> states;
        const auto records = saved.value("profiles").toArray();
        for (const auto& value : records) {
            const auto record = value.toObject();
            const auto profile = record.value("profile").toString();
            profiles.append(profile);
            const auto rows = record.value("documents").toObject().value("modlist.txt").toObject().value("rows").toArray();
            for (const auto& row : rows) {
                const auto item = row.toObject();
                const auto marker = item.value("marker");
                if (marker == "+" || marker == "-")
                    states[folded(item.value("name").toString())].insert(profile, marker == "+");
            }
        }
        for (const auto& name : installed.names()) {
            const auto folder = root.child(name);
            if (folder.id() != installed.directories.value(name)) throw std::runtime_error("Mod directory changed");
            auto meta = metadata(pins, childPath(folder.path(), "meta.ini"), true, issues);
            if (meta.digest.isNull()) continue;
            const auto path = meta.fields.value("installationFile");
            const auto id = identifier(meta.fields.value("modid"));
            auto enabled = states.value(folded(name));
            for (const auto& profile : std::as_const(profiles))
                if (!enabled.contains(profile)) enabled.insert(profile, QJsonValue::Null);
            const auto index = mods.size();
            QJsonArray ids;
            for (const auto& [mod, file] : std::as_const(meta.pairs)) {
                ids.append(QJsonArray{mod, file});
                byId[mod].insert(index);
            }
            auto row = sharedFields(meta);
            row.insert("enabled", enabled);
            row.insert("mod", name);
            row.insert("modId", nullable(id));
            row.insert("installationFile", nullable(path));
            row.insert("installedFiles", ids);
            row.insert("identityState", meta.identity);
            row.insert("metaSha256", meta.digest);
            if (meta.identity == "incomplete") incomplete.append(name);
            const auto archive = folded(QString(path).replace('\\', '/').section('/', -1));
            byName[archive].insert(index);
            if (id) byId[id].insert(index);
            mods.append(Mod{row, archive, id, std::move(meta.pairs)});
        }
    }

    void append(QJsonObject& row, const QString& key, qint64 mod, qint64 file, const QString& state) const {
        QJsonArray matches;
        bool linked = false, uncertain = false;
        auto indices = (byName.value(key) | byId.value(mod)).values();
        std::sort(indices.begin(), indices.end());
        for (const auto i : std::as_const(indices)) {
            const auto& item = mods.at(i);
            const auto evidence = item.evidence(key, row, mod, file);
            if (evidence.isEmpty()) continue;
            auto details = item.details;
            details.insert("evidence", evidence);
            matches.append(details);
            if (evidence == "nameAndIds" || evidence == "nameOnly") linked = true;
            if (evidence == "conflict" || evidence == "idsOnly") uncertain = true;
        }
        row.insert("matches", matches);
        row.insert("nameLinked", linked);
        QJsonValue mismatch = QJsonValue::Null;
        if ((linked || !uncertain) && state != "paused" && state != "unknown") mismatch = linked != (state == "installed");
        row.insert("statusMismatch", mismatch);
    }
};

QJsonObject describe(const LocalFolder& folder, const Archive& file, PinnedInputs& pins, QJsonArray& issues,
                     const Associations& associations, bool hashPayload) {
    const auto path = childPath(folder.path(), file.name);
    const auto sidecar = path + ".meta";
    const auto meta = metadata(pins, sidecar, false, issues);
    QString state = meta.readable ? "downloaded" : "unknown";
    QJsonValue hidden = QJsonValue::Null;
    if (meta.readable) {
        hidden = false;
        for (const auto flag : {"paused", "uninstalled", "installed", "removed"}) {
            const auto status = meta.fields.value(flag, "false").toLower();
            if (status == "false" || status == "0") continue;
            if (status != "true" && status != "1") {
                issues.append(QJsonObject{{"path", sidecar}, {"reason", "unexpected-flag"}});
                state = "unknown";
                hidden = QJsonValue::Null;
                break;
            }
            if (QStringView(u"removed") == QLatin1StringView(flag)) hidden = true;
            else if (state == "downloaded") state = flag;
        }
    }
    const auto mod = identifier(meta.fields.value("modID")), id = identifier(meta.fields.value("fileID"));
    auto row = sharedFields(meta);
    row.insert("archive", file.name);
    row.insert("bytes", file.stamp.size);
    row.insert("sha256", nullable(hashPayload ? pins.digest(path, file.stamp.size) : QString{}));
    row.insert("sidecarSha256", nullable(meta.digest));
    row.insert("downloadState", state);
    row.insert("hidden", hidden);
    row.insert("modId", nullable(mod));
    row.insert("fileId", nullable(id));
    associations.append(row, folded(file.name), mod, id, state);
    return row;
}
}

QJsonObject installedMetadata(PinnedInputs& pins, const QString& path) {
    QJsonObject result;
    if (auto raw = pins.read(path, 2 << 20)) {
        Metadata meta;
        meta.parse(*raw, true, true);
        for (auto key = meta.fields.cbegin(); key != meta.fields.cend(); ++key)
            result.insert(key.key(), key.value());
    }
    return result;
}

QJsonObject downloadsReport(const QJsonObject& saved, const QJsonObject& request) {
    const auto paths = saved.value("paths").toObject();
    const Selection select(request.value("archives"));
    const LocalFolder folder(paths.value("downloads").toString()), root(paths.value("mods").toString());
    const auto files = inventory(folder, select);
    const InstalledMods installed(root);
    auto issues = installed.issues;
    PinnedInputs pins;
    const Associations associations(saved, root, installed, pins, issues);
    QJsonArray rows, identical;
    QHash<QString, qsizetype> groups;
    QList<QJsonArray> names;
    const bool selected = !select.names.isEmpty();
    auto keys = selected ? select.order : files.keys();
    if (!selected) std::sort(keys.begin(), keys.end(), [](const auto& a, const auto& b) {
        return a.toUcs4() < b.toUcs4();
    });
    for (const auto& key : std::as_const(keys)) {
        const auto it = files.constFind(key);
        if (it == files.cend() || !it->stamp.regular) {
            const bool missing = it == files.cend();
            issues.append(QJsonObject{{"archive", missing ? select.names.value(key) : it->name},
                                      {"reason", missing ? "not-found" : "unsafe-archive"}});
            continue;
        }
        const auto row = describe(folder, *it, pins, issues, associations, selected);
        rows.append(row);
        const auto digest = row.value("sha256").toString();
        if (digest.isEmpty()) continue;
        if (!groups.contains(digest)) {
            groups.insert(digest, names.size());
            names.append(QJsonArray{});
        }
        names[groups.value(digest)].append(it->name);
    }
    for (const auto& group : std::as_const(names)) if (group.size() > 1) identical.append(group);
    pins.recheck();
    if (inventory(folder, select) != files || InstalledMods(root) != installed)
        throw std::runtime_error("Downloads or installed directories changed");
    recheckSaved(saved);
    return {{"schema", "mo2-bridge/downloads/1"}, {"source", "saved"}, {"liveVerified", false},
            {"game", saved.value("game")}, {"paths", paths},
            {"profiles", QJsonArray::fromStringList(associations.profiles)},
            {"complete", saved.value("complete").toBool() && issues.isEmpty()}, {"issues", issues},
            {"archives", rows}, {"incompleteIdentities", associations.incomplete}, {"identicalArchives", identical}};
}
}
