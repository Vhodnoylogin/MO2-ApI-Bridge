#include "environment_input.h"
#include "json_wire.h"
#include "plugin_graph.h"
#include "text.h"
#include <QJsonDocument>
#include <QUrl>
#include <QDir>
#include <algorithm>
#include <stdexcept>

namespace bridge::environment {
bool Layout::sameHost(const Layout& b) const {
    return instance == b.instance && boot == b.boot && profile == b.profile && profiles == b.profiles &&
        game == b.game && gameId == b.gameId && loaderName == b.loaderName &&
        version == b.version && plugins == b.plugins &&
        hostExe == b.hostExe && mods == b.mods && overwrite == b.overwrite && managers == b.managers &&
        enabled == b.enabled && menu.settings == b.menu.settings && menu.menu == b.menu.menu && menu.recent == b.menu.recent;
}

QJsonObject Lease::identity(const Layout& host) const {
    return {{"schema", Schema}, {"instanceId", host.instance}, {"serverBootId", host.boot},
            {"profile", host.profile}, {"sourceProfile", source}, {"runtime", runtime}, {"leaseId", id}};
}

void require(bool ok, const QString& issue) {
    if (!ok) throw std::invalid_argument(issue.toStdString());
}
QString join(QString root, QString relative) {
    relative.replace('\\', '/');
    require(research::validMember(relative), "Unsafe relative name in environment");
    for (const auto& part : relative.split('/')) root = research::childPath(root, part);
    return root;
}
QString key(const QString& path) {
    const auto raw = QDir::toNativeSeparators(path);
    require(raw.size() > 3 && raw[0].isLetter() && raw.mid(1, 2) == ":\\" &&
            research::validMember(QDir::fromNativeSeparators(raw.mid(3))), "Expected an absolute local environment path");
    return raw.toLower();
}
bool below(const QString& item, const QString& directory) {
    return key(item).startsWith(key(directory) + '\\');
}
QString digest(const QJsonValue& data) { return research::sha256(compactJson(data)); }
QStringList sorted(const QSet<QString>& values) {
    QStringList result = values.values();
    std::sort(result.begin(), result.end(), unicodeLess);
    return result;
}
namespace {
qsizetype fields(const QJsonValue& value) {
    qsizetype size = 0;
    if (value.isObject()) {
        const auto object = value.toObject();
        size = object.size();
        for (const auto& child : object) size += fields(child);
    } else if (value.isArray()) {
        for (const auto& child : value.toArray()) size += fields(child);
    }
    return size;
}
}
QJsonObject parseObject(QByteArray bytes) {
    // JSON has one unquoted colon per member. Comparing with the decoded
    // object catches even differently escaped duplicates at nested levels.
    if (bytes.startsWith("\xef\xbb\xbf")) bytes.remove(0, 3);
    const auto doc = QJsonDocument::fromJson(bytes);
    require(doc.isObject(), "Invalid manager JSON document");
    qsizetype count = 0;
    bool quoted = false;
    for (qsizetype i = 0; i < bytes.size(); ++i) {
        if (quoted && bytes[i] == '\\') ++i;
        else if (bytes[i] == '"') quoted = !quoted;
        else if (!quoted && bytes[i] == ':') ++count;
    }
    require(count == fields(doc.object()), "Duplicate manager JSON field");
    return doc.object();
}
QByteArray readFile(const QString& path, int maxBytes) {
    return research::readRequired(path, maxBytes);
}
std::optional<QByteArray> optional(const QString& path, int maxBytes) {
    return research::readOptional(path, maxBytes);
}
QJsonObject document(const QString& path) { return parseObject(readFile(path)); }
bool folder(const QString& directory) { return research::LocalFolder(directory).exists(); }

QString profilePath(const Layout& host, const QString& name) {
    require(research::validPart(name), "Invalid MO2 profile name");
    const auto result = research::childPath(host.profiles, name);
    require(folder(result), "Profile directory missing");
    return result;
}
QString dataPath(const Layout& host, const QString& mod, const QString& profile) {
    const auto parent = join(host.plugins, "data/" + mod + "/profiles");
    require(research::validPart(profile), "Invalid manager profile name");
    return research::childPath(parent, QString::fromLatin1(QUrl::toPercentEncoding(profile)));
}

research::LocalFolder resultChild(const research::LocalFolder& parent, const QString& leaf, bool exclusive) {
    require(parent.exists() && research::validPart(leaf), "Invalid results directory");
    if (exclusive || !parent.child(leaf).exists())
        require(QDir(parent.path()).mkdir(leaf), "Cannot reserve a new archive directory");
    return parent.child(leaf);
}

QJsonObject orderFiles(const Layout& host, const QString& profile) {
    QJsonObject hashes;
    const auto base = profilePath(host, profile);
    for (const auto* file : {"modlist.txt", "plugins.txt", "loadorder.txt"})
        hashes.insert(file, research::sha256(readFile(join(base, file))));
    return hashes;
}
QStringList active(const Layout& host, const QString& profile) {
    return activeMods(readFile(join(profilePath(host, profile), "modlist.txt")));
}

QStringList activeMods(QByteArrayView raw) {
    auto decoded = research::utf8(raw);
    require(decoded.has_value(), "Invalid UTF-8 mod list");
    QSet<QString> seen;
    QStringList result;
    for (const auto& row : decoded->replace('\r', '\n').split('\n', Qt::SkipEmptyParts)) {
        if (!row.startsWith('+') && !row.startsWith('-')) continue;
        const auto name = row.mid(1);
        const auto folded = research::folded(name);
        require(research::validPart(name) && !seen.contains(folded), "Invalid or duplicate mod name");
        seen.insert(folded);
        if (row.startsWith('+') && !folded.endsWith("_separator")) result.prepend(name);
    }
    return result;
}

QJsonObject pin(const QString& path) {
    research::LocalFolder parent(path.section('\\', 0, -2));
    const auto leaf = path.section('\\', -1);
    const auto stamp = parent.stamp(leaf);
    require(stamp.regular && stamp.size >= 0 && stamp.size <= (256LL << 20), "Unexpected file in environment");
    const auto hash = research::verifiedDigest(path, stamp, QDeadlineTimer(30000));
    return {{"sha256", hash}, {"size", stamp.size}};
}
QJsonObject Inventory::evidence() const {
    return {{"files", files.size()}, {"directories", directories.size()}, {"bytes", bytes},
            {"sha256", fingerprint()}};
}
QString Inventory::fingerprint() const {
    // Root Builder 5.1.1 uses ASCII paths. This matches the sorted source
    // inventory used by the standalone verifier, omitting generated bytecode.
    return digest(QJsonObject{{"files", files}, {"directories", QJsonArray::fromStringList(directories)}});
}

Inventory scan(const QString& path, Kind kind, const QSet<QString>& bound) {
    Inventory result;
    research::LocalFolder parent(path);
    if (!parent.exists()) return result;
    QList<QString> pending{QString{}};
    QSet<QString> seen;
    while (!pending.isEmpty()) {
        const auto prefix = pending.takeLast();
        const auto here = prefix.isEmpty() ? parent : parent.nearby(join(path, prefix));
        require(here.exists(), "Folder changed during inspection");
        result.directories.append(prefix);
        for (const auto& item : here.entries()) {
            const auto relative = prefix.isEmpty() ? item.name : prefix + '/' + item.name;
            const auto name = research::folded(item.name);
            if (kind == Kind::Plugin && (name == "__pycache__" || name.endsWith(".pyc"))) continue;
            if (kind == Kind::Root || kind == Kind::Game) {
                if (name == "data" || name == "data files" || name == "saves" || name == "morrowind.ini") continue;
                if (kind == Kind::Game && prefix.isEmpty() && name == "d3dx9_42.log") continue;
            }
            require(seen.size() < 20000 && !seen.contains(research::folded(relative)), "Ambiguous or oversized root inventory");
            seen.insert(research::folded(relative));
            const auto member = research::childPath(here.path(), item.name);
            if (bound.contains(key(member))) continue; // independently proven RootDNA links
            require(!item.redirected, "Unexpected redirect in " + relative);
            if (item.directory) pending.append(relative);
            else {
                const auto data = pin(member);
                const auto size = data.value("size").toInteger();
                result.bytes += size;
                require(size == item.size && result.bytes <= (2LL << 30), "Root inventory changed or exceeds 2 GiB");
                require((kind == Kind::Game && prefix.isEmpty() && (name == "skyrimvr.exe" || name == "skyrimse.exe")) ||
                        linkCount(member) == 1, "Unexpected hard link in " + relative);
                result.files.insert(relative, data);
            }
        }
    }
    std::sort(result.directories.begin(), result.directories.end(), unicodeLess);
    return result;
}
}
