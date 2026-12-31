#include "environment_resources.h"
#include "guarded_file.h"
#include "host_files.h"
#include "text.h"
#include <QDir>
#include <QRegularExpression>

namespace bridge::environment {
namespace {
constexpr auto RegistryName = "environment-resources.json";
constexpr auto MaxRegistry = 256 << 10;
constexpr auto MaxCalibration = 1 << 20;
constexpr auto Completed = "bonetimecalibrationcompleted";
constexpr auto Height = "fcharacterheightoffset";

QMap<QString,QString> calibrationValues(const QByteArray& raw) {
    auto text = research::utf8(raw);
    require(text && !text->contains(QChar::Null), "Expected UTF-8 preferences");
    QMap<QString,QString> values;
    bool active = false, seen = false;
    for (const auto& line : text->replace('\r', '\n').split('\n')) {
        auto entry = line.trimmed();
        if (entry.isEmpty() || entry.startsWith(';') || entry.startsWith('#')) continue;
        if (entry.startsWith('[')) {
            const auto section = entry.section(';', 0, 0).trimmed();
            require(section.size() >= 3 && section.endsWith(']') && section.count(']') == 1 &&
                    section.count('[') == 1, "Invalid preferences section");
            active = section.mid(1, section.size() - 2).trimmed().compare("vr", Qt::CaseInsensitive) == 0;
            require(!active || !seen, "Duplicate VR preferences section");
            seen |= active;
        } else if (active) {
            const auto key = entry.section('=', 0, 0).trimmed().toLower();
            if (key != Completed && key != Height) continue;
            require(!values.contains(key) && entry.contains('='), "Ambiguous VR preferences");
            values.insert(key, entry.section('=', 1).trimmed());
        }
    }
    return values;
}

std::optional<QByteArray> registration(const QString& path) {
    const disk::ReadLock held(path);
    if (held.missing()) return {};
    return readFile(path, MaxRegistry);
}
}

bool Registry::validId(const QString& id) {
    static const QRegularExpression allowed(R"(\A[A-Za-z0-9][A-Za-z0-9._-]{0,63}\z)");
    return allowed.match(id).hasMatch() && !id.endsWith('.');
}

Registry Registry::load(const QString& directory) {
    require(!directory.isEmpty(), "Resource registry location was not configured");
    Registry result;
    result.path = join(research::localPath(directory), RegistryName);
    const auto raw = registration(result.path);
    if (!raw) return result;
    const auto config = parseObject(*raw);
    require(config.size() == 2 && config.value("schema") == ResourceSchema &&
            config.value("entries").isArray(), "Invalid environment resource registry");
    const auto rows = config.value("entries").toArray();
    require(rows.size() <= 256, "Too many registered resources");
    static const QRegularExpression sha256(R"(\A[0-9a-f]{64}\z)");
    QSet<QString> identifiers;
    for (const auto& item : rows) {
        const auto row = item.toObject();
        Resource resource{row.value("resourceId").toString(), row.value("kind").toString(),
                          QDir::toNativeSeparators(row.value("source").toString()),
                          row.value("sha256").toString(), {}};
        if (resource.kind == "stagedPlugin") {
            resource.destination = row.value("destination").toString();
            require(row.size() == 5 && Resource::pluginDestination(resource.destination),
                    "Expected a registered SKSE plugin destination");
        } else require(row.size() == 4 && resource.kind == "vrCalibration", "Unexpected resource type or fields");
        const auto id = resource.id.toLower();
        require(validId(resource.id) && !identifiers.contains(id) && sha256.match(resource.sha256).hasMatch(),
                "Ambiguous or invalid resource identifier or digest");
        (void)key(resource.source); // Lexical validation only. Do not open unrelated sources.
        identifiers.insert(id);
        result.entries.insert(resource.id, resource);
    }
    result.sha = research::sha256(*raw);
    return result;
}

QJsonObject Registry::inventory(const QString& directory) {
    QJsonObject result{{"schema", ResourceSchema}, {"state", "invalid"}, {"entries", QJsonArray{}}};
    try {
        const auto registry = load(directory);
        QJsonArray entries;
        for (const auto& entry : registry.entries) entries.append(entry.describe());
        result.insert("state", registry.sha.isEmpty() ? "absent" : "loaded");
        result.insert("entries", entries);
    } catch (const std::exception&) {} // No untrusted paths in the HTTP inventory.
    return result;
}

Resource Registry::find(const QString& kind, const QString& id, const QString& hash) const {
    const auto it = entries.constFind(id);
    require(it != entries.cend() && it->kind == kind && it->sha256 == hash,
            "No matching registered resource");
    return *it;
}
void Registry::recheck() const {
    const auto raw = registration(path);
    require(raw && !sha.isEmpty() && research::sha256(*raw) == sha, "Resource registry changed");
}
bool Resource::pluginDestination(const QString& path) {
    const auto leaf = path.section('/', 2);
    return path.startsWith("SKSE/Plugins/") && research::validPart(leaf) && leaf.size() > 4 &&
           leaf.size() <= 255 && leaf.endsWith(".dll", Qt::CaseInsensitive);
}
QJsonObject Resource::describe() const {
    QJsonObject result{{"resourceId", id}, {"kind", kind}, {"sha256", sha256}};
    if (!destination.isEmpty()) result.insert("destination", destination);
    return result;
}
research::FileStamp Resource::verify(QByteArray* bytes) const {
    const disk::ReadLock held(source);
    require(!held.missing(), "Missing registered resource");
    const auto stamp = files::stamp(source);
    const auto limit = kind == "vrCalibration" ? MaxCalibration : (256 << 20);
    require(stamp.regular && stamp.size > 0 && stamp.size <= limit &&
            research::verifiedDigest(source, stamp, QDeadlineTimer(30000), bytes) == sha256,
            "Invalid registered resource size or SHA-256");
    return stamp;
}

Calibration Calibration::read(const Registry& registry, const QJsonObject& request) {
    Calibration result;
    result.source = registry.find("vrCalibration", request.value("resourceId").toString(),
                                  request.value("sourceSha256").toString());
    QByteArray bytes;
    result.original = result.source.verify(&bytes);
    const auto values = calibrationValues(bytes);
    result.height = values.value(Height);
    static const QRegularExpression numeric(R"(\A[+-]?[0-9]{1,3}(?:\.[0-9]{1,8})?\z)");
    require(values.value(Completed) == "1" && numeric.match(result.height).hasMatch(),
            "A completed VR calibration with a numeric height is required");
    return result;
}
void Calibration::remember(const QMap<QString,QByteArray>& inputs) {
    present = inputs.contains("skyrimprefs.ini");
    const auto bytes = inputs.value("skyrimprefs.ini");
    require(calibrationValues(bytes).isEmpty(), "The donor already contains VR calibration preferences");
    before = research::sha256(bytes);
}
QMap<QString,QString> Calibration::settings() const {
    return {{"bOneTimeCalibrationCompleted", "1"}, {"fCharacterHeightOffset", height}};
}
void Calibration::record(const QByteArray& preferences) {
    checkPreferences(preferences);
    prepared = research::sha256(preferences);
}
void Calibration::checkPreferences(const QByteArray& preferences) const {
    const auto values = calibrationValues(preferences);
    require(values.value(Completed) == "1" && values.value(Height) == height,
            "VR preferences do not match the requested calibration");
}
void Calibration::checkSource() const {
    require(source.verify() == original, "Registered calibration was replaced");
}
QJsonObject Calibration::receipt() const {
    require(!prepared.isEmpty(), "No verified calibration receipt");
    return {{"resourceId", source.id}, {"sourceSha256", source.sha256}, {"heightOffset", height},
            {"beforePresent", present}, {"beforeSha256", before}, {"preparedSha256", prepared},
            {"sourceVerified", true}, {"preferencesVerified", true}};
}
}
