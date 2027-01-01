#include "update_response.h"
#include "json_wire.h"
#include <QJsonDocument>
#include <QJsonObject>

namespace bridge::updates {
namespace {
qint64 integer(const QJsonValue& value, const QJsonValue& hint, qint64 fallback) {
    if (value.isDouble() && !floatToken(value,hint)) return value.toInteger(fallback);
    if (!value.isString()) return fallback;
    bool ok;
    const auto result = value.toString().toLongLong(&ok);
    return ok ? result : fallback;
}
}

std::optional<QJsonArray> parseFiles(const QByteArray& payload) {
    const auto doc = QJsonDocument::fromJson(payload);
    const auto files = doc.object().value("files");
    if (!files.isArray()) return {};
    const auto numbers = numberHints(payload).toObject().value("files").toArray();
    static const QStringList category{"0","main","update","optional","old","miscellaneous","deleted","archived"};
    QJsonArray rows;
    for (const auto& value : files.toArray()) {
        const auto entry = value.toObject();
        const auto hints = numbers.at(rows.size()).toObject();
        auto get = [&](const char* key, qint64 fallback) {
            return integer(entry.value(key),hints.value(key),fallback);
        };
        const auto id = get("file_id",0);
        if (id <= 0) return {};
        for (auto key : {"name","file_name","version"})
            if (entry.contains(key) && !entry.value(key).isNull() && !entry.value(key).isString()) return {};
        const auto section = get("category_id",0);
        const auto raw = entry.value("uploaded_timestamp");
        const auto time = raw.isUndefined() || raw.isNull() || raw == "" ? 0 : get("uploaded_timestamp",-1);
        if (time < 0 || time > 253402300799LL) return {};
        rows.append(QJsonObject{{"name",entry.value("name").toString()},{"fileName",entry.value("file_name").toString()},
            {"fileId",id},{"category",section >= 0 && section < category.size() ? category[section] : QString::number(section)},
            {"version",entry.value("version").toString()},{"time",time}});
    }
    return rows;
}
}
