#include "inventory.h"
#include <stdexcept>

namespace research {
qint64 unixNanoseconds(qint64 ticks) {
    constexpr qint64 epoch = 116444736000000000LL;
    if (ticks < epoch + INT64_MIN / 100 || ticks > epoch + INT64_MAX / 100)
        throw std::runtime_error("File time outside supported range");
    return (ticks - epoch) * 100;
}
QString extended(const QString& path) {
    return path.size() < 248 ? path : QStringLiteral("\\\\?\\") + path;
}
QString Layer::filePath(const PhysicalFile& file) const {
    return extended(path + '\\' + QString(file.relative).replace('/', '\\'));
}

QJsonObject Layer::provider(const PhysicalFile& file, qsizetype priority) const {
    return {{"name", name}, {"kind", kind}, {"priority", qint64(priority)},
            {"path", filePath(file)}, {"size", file.size}, {"modifiedNs", file.modified}};
}

bool pluginFile(const QString& key) {
    return key.endsWith(".esm") || key.endsWith(".esp") || key.endsWith(".esl");
}
QString booleanText(bool value) { return value ? "True" : "False"; }
QString listText(const QStringList& list) {
    QStringList items;
    for (const auto& value : list) {
        const QChar quote = value.contains('\'') && !value.contains('"') ? '"' : '\'';
        items << quote + QString(value).replace("\\", "\\\\").replace(quote, QString('\\') + quote)
                    .replace("\n", "\\n").replace("\r", "\\r").replace("\t", "\\t") + quote;
    }
    return '[' + items.join(", ") + ']';
}
QString physicalPath(const QString& indexedPath) {
    // Only unwrap prefixes added by Layer::filePath. LocalFolder still
    // validates the drive, components and each ancestor on every read.
    return indexedPath.startsWith("\\\\?\\") ? indexedPath.mid(4) : indexedPath;
}
void increment(QJsonObject& counts, const QString& name, qint64 amount) {
    counts.insert(name, counts.value(name).toInteger() + amount);
}
void ProviderMap::add(const QString& key, Provider ref) {
    auto& list = chains[key];
    if (list.isEmpty()) keys.append(key);
    list.append(ref);
}
const Provider* ProviderMap::first(const QString& key) const {
    auto it = chains.constFind(key);
    return it == chains.cend() ? nullptr : &it->first();
}
}
