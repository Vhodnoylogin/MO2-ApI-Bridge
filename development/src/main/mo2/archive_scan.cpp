#include "archive_scan.h"
#include "runtime_paths.h"
#include "guarded_file.h"
#include "install_paths.h"
#include "mo2_archive.h"
#include "request_values.h"
#include "text.h"
#include <QDir>
#include <QMutexLocker>
#include <QTemporaryDir>
#include <algorithm>

namespace bridge::install {
using input::invalid;
using research::childPath;
using research::localPath;
using research::verifiedDigest;
namespace {
[[noreturn]] void failure(const QString& what) { throw std::runtime_error(what.toStdString()); }

QString absoluteFile(QString path) {
    path.replace('/','\\');
    const auto at = path.lastIndexOf('\\');
    if (at < 2 || !research::validPart(QStringView(path).sliced(at + 1)))
        invalid("Expected a local absolute file path");
    return childPath(localPath(path.left(qMax<qsizetype>(at,3))),path.mid(at + 1));
}

struct Payload {
    QString digest;
    qint64 bytes;
    QByteArray xml;
};

struct Extraction {
    archives::Reader& reader;
    const Catalog& messages;
    const QDeadlineTimer& timer;
    const QJsonObject& settings;

    QMap<QString,Payload> read(const Index& index, const QStringList& paths) const {
        const auto prefix = settings.value("unpackDirName").toString("mo2aibridge-unpack");
        if (!research::validPart(prefix)) invalid("Invalid extraction directory name");
        const auto root = runtime::area("scratch");
        QTemporaryDir scratch(QDir(root.path()).filePath(prefix + "-XXXXXX"));
        if (!scratch.isValid() || !QDir(scratch.path()).mkdir("files")) failure("Cannot create archive scratch directory");
        const auto dest = localPath(scratch.filePath("files"));
        archives::Selection selected;
        QMap<QString,QString> wanted;
        for (const auto& path : paths) {
            const auto leaf = QString::number(selected.size()) + ".bin";
            selected.insert(path,leaf);
            wanted.insert(leaf,path.toLower());
        }
        {
            const research::LocalFolder lockedTarget(dest);
            if (!lockedTarget.exists()) failure("Archive extraction target changed");
            reader.extract(selected,dest);
        }
        const auto filesFound = disk::inventory(dest,{},1,true);
        if (filesFound.failures || filesFound.files.size() != wanted.size())
            failure(messages("err.nativeInstall",{{"reason","selected-extraction-inventory"}}));
        QMap<QString,Payload> hashes;
        for (const auto& entry : filesFound.files) {
            const auto key = wanted.take(entry);
            if (key.isEmpty()) failure(messages("err.nativeInstall",{{"reason","selected-extraction-inventory"}}));
            const auto path = absoluteFile(dest + "\\" + entry);
            disk::ReadLock lock(path);
            const auto stamp = files::stamp(path);
            const bool xml = index.configs.contains(index.members.value(key));
            if (lock.missing() || !stamp.regular || stamp.size != index.sizes.value(key,-1) ||
                (xml && stamp.size > fomod::ConfigLimit)) invalid(messages("err.installFiles"));
            auto& payload = hashes[key];
            payload.bytes = stamp.size;
            payload.digest = verifiedDigest(path,stamp,timer,xml ? &payload.xml : nullptr);
        }
        if (!scratch.remove()) failure("Cannot remove archive scratch directory");
        return hashes;
    }
};
}

struct ArchiveCache::Entry {
    QString archive, digest;
    research::FileStamp stamp;
    Index index;
    QMap<QString,Payload> hashes;
    QList<fomod::Document> parsed;
};

QString localArchive(QString path, const Catalog& messages) {
    try { return absoluteFile(path); }
    catch (...) { invalid(messages("err.noArchive",{{"archive",path}})); }
}

void Archive::verify() const {
    if (!pin || pin->missing() || files::stamp(path) != stamp) invalid("Archive changed");
}

Archive ArchiveCache::inspect(const QJsonObject& body, bool discover, const QJsonArray& mappings) {
    const auto seconds = settings.value("timeouts").toObject().value("unpack").toDouble(1800);
    if (!(seconds > 0 && seconds <= INT_MAX / 1000)) invalid("Invalid unpack timeout");
    const QDeadlineTimer timer(qMax<qint64>(1,qint64(seconds * 1000)));
    Archive result;
    result.path = localArchive(body.value("archive").toString(),messages);
    const auto expected = body.value("archiveSha256").toString().toLower();
    const bool requireHash = !discover || body.contains("archiveSha256");
    if (requireHash && !digestValid(expected)) invalid(messages("err.archiveHash"));
    // Downloads shared across instances may have several NTFS names.
    // No writes or deletes on the archive. FILE_SHARE_READ excludes writes
    // through all aliases while digest, selection and installation are bound.
    result.pin = std::make_shared<disk::ReadLock>(result.path,disk::ReadLock::Names::SharedReadOnlyArchive);
    if (result.pin->missing()) invalid(messages("err.noArchive",{{"archive",result.path}}));
    result.stamp = files::stamp(result.path);
    result.digest = verifiedDigest(result.path,result.stamp,timer);
    if (requireHash && expected != result.digest) invalid(messages("err.archiveHash"));

    // Run on a worker. Serialize cache misses only for this session. Neither
    // a GUI callback nor a MO2 handle is held while waiting for the extractor.
    QMutexLocker guard(&mutex);
    if (timer.hasExpired()) failure("Archive wait timeout");
    std::unique_ptr<archives::Reader> reader;
    auto cached = last;
    if (!cached || cached->archive != result.path || cached->digest != result.digest ||
        cached->stamp != result.stamp) {
        cached = std::make_shared<Entry>();
        cached->archive = result.path;
        cached->digest = result.digest;
        cached->stamp = result.stamp;
        reader = openArchive(result.path,timer);
        cached->index = listing(reader->entries());
    }
    const auto& index = cached->index;
    const auto selection = body.value("selection").toObject();
    if (!mappings.isEmpty() && !index.configs.isEmpty() && selection.isEmpty())
        invalid(messages("err.installSelection"));
    if (mappings.isEmpty() && !discover && index.configs.size() != 1)
        invalid("Selection requires exactly one FOMOD");
    QSet<QString> needed;
    for (const auto& config : index.configs) needed.insert(config.toLower());
    for (const auto& row : mappings) {
        const auto source = row.toObject().value("source").toString();
        const auto key = source.toLower();
        if (!index.members.contains(key)) invalid(messages("err.noPathInArchive",{{"path",source}}));
        needed.insert(key);
    }
    QStringList missing;
    for (const auto& key : std::as_const(needed))
        if (!cached->hashes.contains(key)) missing.append(index.members.value(key));
    if (!missing.isEmpty()) {
        std::sort(missing.begin(),missing.end());
        if (!reader) reader = openArchive(result.path,timer);
        const Extraction extract{*reader,messages,timer,settings};
        cached->hashes.insert(extract.read(index,missing));
        result.extracted = missing.size();
    }
    if (mappings.isEmpty()) {
        if (cached->parsed.isEmpty()) {
            QList<fomod::Document> docs;
            for (const auto& config : index.configs)
                docs.append(fomod::parse(config,cached->hashes.value(config.toLower()).xml));
            cached->parsed = std::move(docs);
        }
        result.configs = cached->parsed;
        result.members = index.members;
    } else {
        QJsonArray configs, rows;
        for (const auto& path : index.configs)
            configs.append(QJsonObject{{"path",path},{"sha256",cached->hashes.value(path.toLower()).digest}});
        for (const auto& mapping : mappings) {
            auto row = mapping.toObject();
            const auto payload = cached->hashes.value(row.value("source").toString().toLower());
            row.insert("sha256",payload.digest);
            row.insert("bytes",payload.bytes);
            rows.append(row);
        }
        result.evidence = {{"schemaVersion",1},{"archive",result.path},{"archiveSha256",result.digest},
                           {"archiveBytes",result.stamp.size},{"selection",selection},{"fomod",configs},{"files",rows}};
    }
    result.verify();
    last = std::move(cached);
    return result;
}
}
