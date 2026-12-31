#include "provenance.h"
#include "local_input.h"
#include "json_wire.h"
#include "host_files.h"
#include "text.h"
#include <QJsonArray>
#include <QJsonDocument>
#include <QSettings>
#include <algorithm>
#include <optional>

namespace bridge::metadata {
namespace {
using Pairs = QList<std::pair<qint64, qint64>>;

std::optional<Pairs> pairs(const QJsonValue& files, int limit, const QJsonArray& hints = {}) {
    if (!files.isArray() || files.toArray().size() > std::max(limit, 0)) return {};
    Pairs result;
    for (const auto& entry : files.toArray()) {
        const auto row = entry.toObject();
        const auto hint = hints.at(result.size()).toObject();
        if (floatToken(row.value("modId"), hint.value("modId")) ||
            floatToken(row.value("fileId"), hint.value("fileId"))) return {};
        const auto mod = id(row.value("modId")), file = id(row.value("fileId"));
        if (mod < 0 || file < 0) return {};
        result.append(std::pair{mod, file});
    }
    std::sort(result.begin(), result.end());
    return result;
}

QJsonValue normalize(const QString& field, const QJsonValue& value) {
    if (field == "nexusId") {
        const auto number = id(value, true);
        return number < 0 ? QJsonValue(QJsonValue::Null) : QJsonValue(number);
    }
    auto key = value.toString();
    if (key.isEmpty()) return QJsonValue::Null;
    if (field == "archive" || field == "installationFile")
        key = research::folded(key.replace('\\', '/').section('/', -1));
    return key;
}

QJsonValue nullable(QJsonValue value) { return value.isUndefined() ? QJsonValue(QJsonValue::Null) : value; }
}

qint64 id(const QJsonValue& value, bool allowZero) {
    qint64 number = -1;
    if (value.isString()) {
        bool ok;
        number = value.toString().toLongLong(&ok);
        if (!ok) return -1;
    } else if (value.isDouble() && value.toVariant().typeId() != QMetaType::Double)
        number = value.toInteger(-1);
    return number > 0 || (allowZero && number == 0) ? number : -1;
}

Files installed(const QString& root, int limit) {
    try {
        const auto folder = research::LocalFolder(research::localPath(root));
        const auto path = research::childPath(folder.path(), "meta.ini");
        const disk::ReadSettings pin(path);
        if (pin.missing()) return {.error="native-metadata-unavailable"};
        QSettings ini(path, QSettings::IniFormat);
        ini.setFallbacksEnabled(false);
        if (ini.status() != QSettings::NoError) return {.error="native-metadata-unreadable"};
        if (!ini.contains("installedFiles/size")) return {.error="installed-files-unavailable"};
        const auto declared = ini.value("installedFiles/size");
        bool valid = false;
        const auto count = declared.toLongLong(&valid);
        if (declared.typeId() == QMetaType::Bool || !valid) return {.error="installed-files-invalid"};
        if (count < 0 || count > std::max(0, limit)) return {.error="installed-files-limit"};
        if (ini.beginReadArray("installedFiles") != count) return {.error="installed-files-invalid"};
        QJsonArray rows;
        for (int i = 0; i < count; ++i) {
            ini.setArrayIndex(i);
            rows.append(QJsonObject{{"modId", QJsonValue::fromVariant(ini.value("modid"))},
                                    {"fileId", QJsonValue::fromVariant(ini.value("fileid"))}});
        }
        ini.endArray();
        if (ini.status() != QSettings::NoError)
            return {.error="native-metadata-unreadable"};
        return {rows, {}};
    } catch (...) { return {.error="native-metadata-unavailable"}; }
}

QJsonObject assess(const QJsonValue& record, const QJsonObject& target, const Files& installed, int limit, const QJsonObject& hints) {
    QString state = "unknown";
    QJsonArray checks, reasons;
    bool mismatch = false, unknown = false;
    const auto nativeHints = hints.value("nativeMetadata").toObject();
    const auto check = [&](const QString& field, QJsonValue recorded, QJsonValue current) {
        const auto a = floatToken(recorded, nativeHints.value(field)) ? QJsonValue(QJsonValue::Null) : normalize(field, recorded);
        const auto b = normalize(field, current);
        const bool known = !a.isNull() && !b.isNull();
        mismatch |= known && a != b;
        unknown |= !known;
        checks.append(QJsonObject{{"field", field}, {"recorded", nullable(recorded)}, {"current", nullable(current)},
                                  {"state", !known ? "unknown" : a == b ? "match" : "mismatch"}});
    };
    const auto row = record.toObject();
    if (record.isNull()) state = "absent";
    else if (!record.isObject()) {
        state = "malformed";
        reasons.append("record-not-object");
    } else if (floatToken(row.value("schemaVersion"), hints.value("schemaVersion")) ||
             !row.value("schemaVersion").isDouble() || id(row.value("schemaVersion")) != 1)
        reasons.append("unsupported-schema");
    else {
        check("archive", row.value("archive"), target.value("installationFile"));
        if (!row.value("nativeMetadata").isObject()) reasons.append("missing-native-metadata");
        else {
            const auto native = row.value("nativeMetadata").toObject();
            for (const auto* field : {"installationFile", "version", "nexusId", "gameName"})
                check(field, native.value(field), target.value(field));
            const auto raw = native.value("installedFiles");
            const auto a = pairs(raw, limit, nativeHints.value("installedFiles").toArray());
            const auto b = pairs(installed.rows, limit);
            if (!a || !b) {
                checks.append(QJsonObject{{"field", "installedFiles"}, {"state", "unknown"}});
                reasons.append(installed.error.isEmpty() ? "installed-files-unavailable" : installed.error);
            } else {
                mismatch |= *a != *b;
                checks.append(QJsonObject{{"field", "installedFiles"}, {"recorded", raw}, {"current", installed.rows},
                                           {"state", *a == *b ? "match" : "mismatch"}});
            }
        }
        if (mismatch) state = "stale";
        else if (reasons.isEmpty() && !unknown) state = "metadata-match";
        else if (reasons.isEmpty()) reasons.append("metadata-incomplete");
    }
    return {{"state", state}, {"scope", "native-metadata"}, {"archiveHashVerified", false},
            {"payloadHashesVerified", false}, {"checks", checks}, {"reasons", reasons}};
}

QJsonObject attach(QJsonObject card, const QVariant& raw, bool available, const QJsonObject& target, int limit) {
    QJsonValue record = QJsonValue::Null;
    QString error;
    QJsonObject hints;
    if (!available) error = "setting-unavailable";
    else if (!raw.isNull()) {
        const auto data = raw.toByteArray();
        const auto wrapped = "[" + data + "]";
        const auto values = QJsonDocument::fromJson(wrapped).array();
        if (values.size() == 1) {
            record = values.first();
            hints = numberHints(wrapped).toArray().at(0).toObject();
        }
        else error = "invalid-json";
    }
    Files sources;
    if (record.toObject().value("nativeMetadata").isObject())
        sources = installed(target.value("path").toString(), limit);
    auto status = assess(record, target, sources, limit, hints);
    if (!error.isEmpty()) {
        status.insert("state", available ? "malformed" : "unknown");
        status.insert("reasons", QJsonArray{error});
    }
    card.insert("installProvenance", record);
    card.insert("installProvenanceStatus", status);
    return card;
}
}
