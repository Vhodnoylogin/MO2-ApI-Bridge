#include "plugin_markers.h"
#include "plugin_graph.h"
#include "text.h"
#include <QTextStream>
#include <algorithm>

namespace bridge::order {
Markers::Markers(QByteArray input) : contents(std::move(input)) {
    const bool bom = contents.startsWith("\xef\xbb\xbf");
    QStringList text;
    if (!bom) {
        QTextStream stream(contents);
        stream.setEncoding(QStringConverter::System);
        text = stream.readAll().split('\n');
    }
    qsizetype begin = bom ? 3 : 0;
    for (qsizetype index = 0; begin <= contents.size(); ++index) {
        const auto newline = contents.indexOf('\n', begin);
        const auto size = (newline < 0 ? contents.size() : newline) - begin;
        const auto line = QByteArrayView(contents).sliced(begin, size);
        QString key = bom ? research::utf8(line, false).value_or(QString{}) : text.value(index);
        if (key.startsWith('*')) key.remove(0, 1);
        lines.append({begin, size, key.trimmed().toLower(), line.startsWith('*')});
        begin += size + 1;
    }
}

QJsonValue Markers::activation(const QStringList& known) const {
    QHash<QString, QString> names;
    for (const auto& name : known) names.insert(name.toLower(), name);
    QJsonObject result;
    for (const auto& line : lines) {
        if (!names.contains(line.key)) continue;
        const auto name = names.value(line.key);
        if (result.contains(name)) return QJsonValue::Null;
        result.insert(name, line.active);
    }
    return result;
}

Edit Markers::update(const QJsonObject& wanted) const {
    Edit result;
    QSet<QString> seen, changed;
    qsizetype pos = 0;
    result.bytes.reserve(contents.size() + wanted.size());
    for (const auto& line : lines) {
        if (line.key.isEmpty() || !wanted.contains(line.key)) continue;
        seen.insert(line.key);
        if (line.active == wanted.value(line.key).toBool()) continue;
        changed.insert(line.key);
        result.bytes.append(contents.constData() + pos, line.begin - pos);
        if (!line.active) result.bytes.append('*');
        pos = line.begin + line.active;
    }
    result.bytes.append(contents.constData() + pos, contents.size() - pos);
    for (const auto& key : wanted.keys()) if (!seen.contains(key)) result.missing.append(key);
    result.changed = changed.values();
    std::sort(result.changed.begin(), result.changed.end(), unicodeLess);
    std::sort(result.missing.begin(), result.missing.end(), unicodeLess);
    return result;
}
}
