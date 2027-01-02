#include "install_paths.h"
#include "local_input.h"
#include "text.h"
#include <QSet>

namespace bridge::install {
QString member(QString value) {
    value.replace('\\', '/');
    if (value.isEmpty() || !research::validMember(value)) return {};
    return value;
}
bool digestValid(const QString& value) {
    if (value.size() != 64) return false;
    for (const auto c : value)
        if (!(c >= '0' && c <= '9') && !(c >= 'a' && c <= 'f') && !(c >= 'A' && c <= 'F')) return false;
    return true;
}
bool inDownloads(const QString& path, const QString& root) {
    try {
        const auto absolute = QString(path).replace('/', '\\');
        const auto leaf = absolute.section('\\', -1);
        if (!research::validPart(leaf)) return false;
        const research::LocalFolder folder(research::localPath(root));
        return absolute.compare(research::childPath(folder.path(), leaf), Qt::CaseInsensitive) == 0 &&
               folder.stamp(leaf).regular;
    } catch (...) { return false; }
}
QJsonArray mappings(const QJsonValue& value) {
    const auto rows = value.toArray();
    if (rows.isEmpty()) throw SelectionError("invalid-files");
    QSet<QString> seen;
    QJsonArray normalized;
    QStringList keys;
    for (qsizetype i = 0; i < rows.size(); ++i) {
        const auto row = rows.at(i).toObject();
        if (row.size() != 2 || !row.contains("source") || !row.contains("destination"))
            throw SelectionError("invalid-mapping", i);
        const auto source = member(row.value("source").toString());
        const auto destination = member(row.value("destination").toString());
        if (source.isEmpty()) throw SelectionError("unsafe-source", i);
        if (destination.isEmpty()) throw SelectionError("unsafe-destination", i);
        const auto src = research::folded(source).split('/');
        const auto key = research::folded(destination);
        const auto dst = key.split('/');
        if (src.contains("meta.ini") || src.last() == "fomod" ||
            (src.contains("fomod") && (src.last() == "moduleconfig.xml" || src.last() == "info.xml" || src.last() == "script.cs")))
            throw SelectionError("metadata-source", i);
        if (dst.contains("meta.ini") || dst.contains("fomod")) throw SelectionError("metadata-destination", i);
        if (dst.first() == "ini tweaks") throw SelectionError("ini-tweaks-destination", i);
        if (seen.contains(key)) throw SelectionError("duplicate-destination", i);
        seen.insert(key);
        keys.append(key);
        normalized.append(QJsonObject{{"source",source},{"destination",destination}});
    }
    for (qsizetype i = 0; i < keys.size(); ++i) {
        const auto& path = keys.at(i);
        for (qsizetype n = path.indexOf('/'); n >= 0; n = path.indexOf('/', n+1))
            if (seen.contains(path.left(n))) throw SelectionError("destination-file-directory-collision", i);
    }
    return normalized;
}

QJsonObject reversal(const QJsonObject& card, bool keep) {
    QJsonArray reasons;
    if (!keep || card.value("archivePath").toString().isEmpty()) reasons.append("archive-unavailable");
    if (card.value("installProvenanceStatus").toObject().value("state") != "metadata-match")
        reasons.append("historical-metadata-not-current");
    const auto record = card.value("installProvenance").toObject();
    const auto selection = record.value("selection");
    const auto digest = record.value("archiveSha256").toString();
    const auto fomod = record.value("fomod");
    QJsonArray files;
    for (const auto& item : record.value("files").toArray()) {
        const auto row = item.toObject();
        files.append(QJsonObject{{"source",row.value("source")},{"destination",row.value("destination")}});
    }
    try { files = mappings(files); }
    catch (const SelectionError&) { files = {}; }
    if (files.isEmpty() || record.value("schemaVersion").toInt() != 1 || !digestValid(digest) ||
        !selection.isObject() || !fomod.isArray() || (!fomod.toArray().isEmpty() && selection.toObject().isEmpty()))
        reasons.append("explicit-selection-inputs-incomplete");
    QJsonValue retry(QJsonValue::Null);
    if (reasons.isEmpty()) {
        QJsonObject body{{"archive",card.value("archivePath")},{"name",card.value("mod")},{"native",true},
                         {"archiveSha256",digest.toLower()},{"files",files},{"selection",selection}};
        retry = QJsonObject{{"route","/install"},{"body",body},{"scope","recorded-selection"},
                            {"requiresRevalidation",true},{"restoresCurrentPayload",false}};
    }
    return {{"complete",false},{"scope","historical-installation"},{"archiveOnlyUndoRestoresSelection",false},
            {"archiveHashVerified",false},{"payloadHashesVerified",false},{"diskAtomic",false},
            {"nativeReinstall",retry},{"reasons",reasons}};
}
}
