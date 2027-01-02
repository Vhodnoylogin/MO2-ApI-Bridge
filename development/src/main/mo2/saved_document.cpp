#include "saved_document.h"
#include "text.h"
#include <QJsonArray>
#include <QSet>
#include <Windows.h>
#include <stdexcept>

namespace research {
namespace {
std::optional<QString> legacyPlugins(const QByteArray& raw, QString& encoding) {
    const UINT page = GetACP();
    const auto size = static_cast<int>(raw.size());
    if (page == CP_UTF8) return std::nullopt;
    QString result(size, Qt::Uninitialized);
    const int n = MultiByteToWideChar(page, MB_ERR_INVALID_CHARS, raw.constData(), size,
                                      reinterpret_cast<wchar_t*>(result.data()), size);
    if (!n) return std::nullopt;
    result.truncate(n);
    // Windows may map undefined bytes to C1 controls that the reference
    // decoder rejects. Never invent a replacement in a plugin identity.
    if (page >= 1250 && page <= 1258)
        for (const QChar c : result)
            if (c.unicode() >= 0x80 && c.unicode() < 0xa0) return std::nullopt;
    encoding = "cp" + QString::number(page);
    return result;
}

}

bool validOrderName(QStringView name, bool plugin) {
    if (name.isEmpty() || name.size() > 512 || name.trimmed() != name ||
        name == u"." || name == u".." || QStringView(u"+-*#;").contains(name.front()) ||
        name.endsWith(u"_separator", Qt::CaseInsensitive)) return false;
    if (plugin && !name.endsWith(u".esm", Qt::CaseInsensitive) &&
        !name.endsWith(u".esp", Qt::CaseInsensitive) &&
        !name.endsWith(u".esl", Qt::CaseInsensitive)) return false;
    int chars = 0;
    for (const QChar c : name) {
        if (c.unicode() < 32 || QStringView(u"<>:\"/\\|?*").contains(c)) return false;
        if (!c.isLowSurrogate() && ++chars > 256) return false;
    }
    return true;
}

namespace {
bool validMod(QChar marker, QStringView name) {
    if (marker == '*') {
        for (auto prefix : {u"DLC: ", u"Creation Club: ", u"Unmanaged: "}) {
            const QStringView part(prefix);
            if (name.startsWith(part)) return validOrderName(name.mid(part.size()), false);
        }
        return false;
    }
    if (marker != '+' && marker != '-') return false;
    if (!name.endsWith(u"_separator", Qt::CaseInsensitive)) return validOrderName(name, false);
    for (auto c : name)
        if (c.unicode() < 32 || QStringView(u"/\\:").contains(c)) return false;
    return name.trimmed() == name;
}

bool lineBreak(QChar c) {
    switch (c.unicode()) {
    case 10: case 11: case 12: case 13: case 28: case 29: case 30:
    case 0x85: case 0x2028: case 0x2029: return true;
    default: return false;
    }
}
}

void visitOrder(const QString& name, QStringView source, const std::function<void(OrderLine)>& visit) {
    const bool mods = name == "modlist.txt";
    QSet<QString> seen;
    for (qsizetype start = 0; start < source.size();) {
        qsizetype end = start;
        while (end < source.size() && !lineBreak(source[end])) ++end;
        const auto line = source.mid(start, end - start);
        start = end + 1;
        if (start < source.size() && source[end] == '\r' && source[start] == '\n') ++start;
        const auto ending = source.mid(end, qMin(start, source.size()) - end);
        const auto body = (line.startsWith(QChar::ByteOrderMark) ? line.mid(1) : line).trimmed();
        if (body.isEmpty() || body.startsWith('#') || body.startsWith(';')) {
            visit({line, ending, {}, {}, true});
            continue;
        }
        const qsizetype prefix = (mods || line.startsWith('*')) ? 1 : 0;
        const auto item = line.mid(prefix);
        const bool valid = !line.startsWith(QChar::ByteOrderMark) &&
            (mods ? validMod(line.front(), item) :
             (!(prefix && name == "loadorder.txt") && validOrderName(item, true)));
        if (valid) {
            const auto key = folded(item.toString());
            if (!seen.contains(key)) {
                visit({line, ending, line.left(prefix), item, true});
                seen.insert(key);
                continue;
            }
        }
        visit({line, ending, {}, {}, false});
    }
}

QJsonObject savedDocument(const QString& name, const std::optional<QByteArray>& raw) {
    QJsonArray rows;
    if (!raw) return {{"status", "missing"}, {"rows", rows}};
    QJsonObject doc{{"status", "present"}, {"bytes", raw->size()}, {"sha256", sha256(*raw)}};
    QString encoding = "utf-8-sig";
    auto text = utf8(*raw);
    if (!text && name == "plugins.txt" && !raw->startsWith("\xef\xbb\xbf"))
        text = legacyPlugins(*raw, encoding);
    if (!text) {
        doc.insert("status", "partial");
        doc.insert("error", "undecodable");
        doc.insert("rows", rows);
        return doc;
    }
    doc.insert("encoding", encoding);
    visitOrder(name, *text, [&](OrderLine row) {
        // Even an empty row consumes at least 12 bytes in the worker response.
        if (rows.size() > (16 * 1024 * 1024) / 12)
            throw std::runtime_error("Research report exceeds 16 MiB. Select one profile or fewer paths.");
        if (!row.valid) {
            rows.append(QJsonObject{{"text", row.text.toString()}, {"unknown", true}});
            doc.insert("status", "partial");
        } else if (row.name.isEmpty()) {
            rows.append(QJsonObject{{"text", row.text.toString()}});
        } else {
            rows.append(QJsonObject{{"name", row.name.toString()}, {"marker", row.marker.toString()}});
        }
    });
    doc.insert("rows", rows);
    return doc;
}
}
