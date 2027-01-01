#include "archive_scan.h"
#include "runtime_paths.h"
#include "guarded_file.h"
#include "install_paths.h"
#include "quiet_process.h"
#include "request_values.h"
#include "text.h"
#include <QDir>
#include <QFile>
#include <QMutexLocker>
#include <QStandardPaths>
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

QString toolPath(const QJsonObject& config, const Catalog& messages) {
    for (const auto& candidate : config.value("sevenZip").toArray()) {
        const auto value = candidate.toString();
        if (value.isEmpty()) continue;
        const auto path = absoluteFile(value);
        if (QFileInfo(path).isFile()) return path;
    }
    const auto found = QStandardPaths::findExecutable("7z.exe");
    if (found.isEmpty()) failure(messages("err.no7z"));
    return absoluteFile(found);
}

struct Tool {
    QString path;
    disk::ReadLock executable, library;
    QString key;
    Tool(const QJsonObject& config, const Catalog& messages, const QDeadlineTimer& deadline)
        : path(toolPath(config,messages)), executable(path), library(dll()) {
        if (executable.missing()) failure(messages("err.no7z"));
        key = path + "\n" + verifiedDigest(path,files::stamp(path),deadline);
        if (!library.missing()) key += verifiedDigest(dll(),files::stamp(dll()),deadline);
    }
    QString dll() const { return path.left(path.lastIndexOf('\\') + 1) + "7z.dll"; }
};

QString run(const Tool& tool, const QStringList& args, const QDeadlineTimer& timer, const Catalog& messages, int tail) {
    QProcess process;
    noConsole(process);
    process.setWorkingDirectory(QFileInfo(tool.path).absolutePath());
    process.setStandardInputFile(QProcess::nullDevice());
    process.start(tool.path,args,QIODevice::ReadOnly);
    if (!process.waitForStarted(int(timer.remainingTime()))) failure(messages("err.no7z"));
    QByteArray output, errors;
    const auto drain = [&] {
        output.append(process.readAllStandardOutput());
        errors.append(process.readAllStandardError());
        if (output.size() > (64 << 20) || errors.size() > (1 << 20) || timer.hasExpired()) {
            process.kill();
            process.waitForFinished(5000);
            failure("Archive tool timeout or output limit");
        }
    };
    while (process.state() != QProcess::NotRunning) {
        process.waitForReadyRead(int(qMin<qint64>(timer.remainingTime(),200)));
        drain();
    }
    drain();
    if (process.exitStatus() != QProcess::NormalExit || process.exitCode() != 0) {
        if (args.first() == "l") failure(messages("err.nativeInstall",{{"reason","archive-listing-failed"}}));
        const auto detail = QString::fromUtf8(errors.isEmpty() ? output : errors).right(tail);
        failure(messages("err.unpack",{{"detail",detail}}));
    }
    const auto text = research::utf8(output);
    if (!text) invalid(messages("err.installFiles"));
    return *text;
}

struct Payload {
    QString digest;
    qint64 bytes;
    QByteArray xml;
};

struct Extraction {
    const Tool& tool;
    const Catalog& messages;
    const QDeadlineTimer& timer;
    const QJsonObject& settings;
    const QString& archive;
    int tail;

    QMap<QString,Payload> read(const Index& index, const QStringList& paths) const {
        const auto prefix = settings.value("unpackDirName").toString("mo2aibridge-unpack");
        if (!research::validPart(prefix)) invalid("Invalid extraction directory name");
        const auto root = runtime::area("scratch");
        QTemporaryDir scratch(QDir(root.path()).filePath(prefix + "-XXXXXX"));
        if (!scratch.isValid() || !QDir(scratch.path()).mkdir("files")) failure("Cannot create archive scratch directory");
        const auto dest = localPath(scratch.filePath("files"));
        QFile list(scratch.filePath("paths.txt"));
        if (!list.open(QIODevice::WriteOnly | QIODevice::NewOnly)) failure("Cannot write archive selection");
        QSet<QString> wanted;
        for (const auto& path : paths) {
            const auto line = '"' + path.toUtf8() + "\"\n";
            if (list.write(line) != line.size()) failure("Cannot write archive selection");
            wanted.insert(path.toLower());
        }
        if (!list.flush()) failure("Cannot write archive selection");
        list.close();
        {
            const disk::ReadLock lockedList(list.fileName());
            const research::LocalFolder lockedTarget(dest);
            if (lockedList.missing() || !lockedTarget.exists()) failure("Archive selection changed");
            run(tool,{"x","-spd","-scsUTF-8","-sccUTF-8","-o" + dest,"-y","-i@" + list.fileName(),"--",archive},
                timer,messages,tail);
        }
        const auto filesFound = disk::inventory(dest,{},1,true);
        if (filesFound.failures || filesFound.files.size() != wanted.size())
            failure(messages("err.nativeInstall",{{"reason","selected-extraction-inventory"}}));
        QMap<QString,Payload> hashes;
        for (const auto& entry : filesFound.files) {
            const auto key = entry.toLower();
            if (!wanted.remove(key)) failure(messages("err.nativeInstall",{{"reason","selected-extraction-inventory"}}));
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
    QString archive, digest, tool;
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

    const Tool tool(settings,messages,timer);
    const auto tail = std::clamp(settings.value("unpackErrorTail").toInt(300),1,65536);
    const Extraction extract{tool,messages,timer,settings,result.path,tail};
    // Run on a worker. Serialize cache misses only for this session. Neither
    // a GUI callback nor a MO2 handle is held while waiting for the extractor.
    QMutexLocker guard(&mutex);
    if (timer.hasExpired()) failure("Archive wait timeout");
    auto cached = last;
    if (!cached || cached->archive != result.path || cached->digest != result.digest ||
        cached->stamp != result.stamp || cached->tool != tool.key) {
        cached = std::make_shared<Entry>();
        cached->archive = result.path;
        cached->digest = result.digest;
        cached->tool = tool.key;
        cached->stamp = result.stamp;
        cached->index = listing(run(tool,{"l","-slt","-sccUTF-8","--",result.path},timer,messages,tail),messages);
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
