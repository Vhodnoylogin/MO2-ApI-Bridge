#include "observation.h"
#include "reader_version.h"
#include "local_input.h"
#include <QJsonDocument>
#include <stdexcept>

namespace research::proof {
namespace {
[[noreturn]] void invalid(const char* reason) { throw std::runtime_error(reason); }

bool exact(const QJsonObject& row, std::initializer_list<const char*> fields) {
    if (size_t(row.size()) != fields.size()) return false;
    for (const auto key : fields) if (!row.contains(key)) return false;
    return true;
}

bool sha(const QJsonValue& value) {
    const auto text = value.toString();
    if (text.size() != 64) return false;
    for (const auto c : text)
        if (!(c >= '0' && c <= '9') && !(c >= 'a' && c <= 'f')) return false;
    return true;
}

bool printable(const QJsonValue& value, int limit) {
    const auto text = value.toString();
    if (text.isEmpty() || text.size() > limit * 2) return false;
    const auto chars = text.toUcs4();
    if (chars.size() > limit) return false;
    for (const auto c : chars) {
        if (!QChar::isPrint(c) || (QChar::isSpace(c) && c != ' ')) return false;
    }
    return true;
}

void bounded(const QJsonObject& reply) {
    // The reference bounds the compact journal with ensure_ascii=True.
    // Non-ASCII UTF-16 units cost six bytes, including surrogate pairs.
    const auto line = QString::fromUtf8(QJsonDocument(reply).toJson(QJsonDocument::Compact));
    qsizetype size = line.size();
    for (const auto ch : line) if (ch.unicode() >= 127) size += 5;
    if (size > 1024 * 1024) invalid("Bridge VFS observation exceeds its journal size bound");
}

void checkSnapshot(const QJsonObject& snapshot, const QJsonObject& target, const QString& profilePath) {
    if (!exact(snapshot, {"state", "observations", "nativeAtomic", "diskAtomic", "externalWritersTracked",
                          "unobservedIntermediateChangesPossible", "mappingRechecked"}) ||
        snapshot.value("state") != "no-observed-divergence" || snapshot.value("mappingRechecked") != true ||
        snapshot.value("diskAtomic") != false || snapshot.value("nativeAtomic") != false ||
        snapshot.value("externalWritersTracked") != false || snapshot.value("unobservedIntermediateChangesPossible") != true)
        invalid("Unknown Bridge VFS snapshot consistency contract");
    const auto observations = snapshot.value("observations").toObject();
    if (!exact(observations, {"before", "after"}) || observations.value("before") != observations.value("after"))
        invalid("Bridge VFS profile, order or mutation generation changed during observation");
    const auto row = observations.value("before").toObject();
    const auto mutation = row.value("bridgeMutation").toObject();
    if (!exact(row, {"serverBootId", "instanceId", "profile", "profilePath", "modCount", "modOrderSha256",
                     "pluginCount", "pluginOrderSha256", "bridgeMutation"}) ||
        row.value("serverBootId") != target.value("expectedServerBootId") ||
        row.value("instanceId") != target.value("expectedInstance") ||
        row.value("profile") != target.value("expectedProfile") ||
        absolutePath(row.value("profilePath")) != profilePath ||
        row.value("modCount").toInteger(-1) < 0 || row.value("pluginCount").toInteger(-1) < 0 ||
        !sha(row.value("modOrderSha256")) || !sha(row.value("pluginOrderSha256")) ||
        !exact(mutation, {"generation", "active"}) || mutation.value("active") != false ||
        mutation.value("generation").toInteger(-1) < 0)
        invalid("Bridge VFS snapshot differs from the exact owned profile or order schema");
}

// Only a valid byte-budget refusal may trigger splitting. A malformed reply,
// an unexpected mapping or a different hash must stop the entire observation.
bool validated(const QJsonObject& reply, const QJsonArray& entries, const QJsonObject& target,
               const QString& profilePath) {
    const auto files = reply.value("files").toArray();
    if (!exact(reply, {"profile", "count", "complete", "snapshot", "files"}) ||
        reply.value("profile") != target.value("expectedProfile") || !reply.value("complete").isBool() ||
        reply.value("count").toInteger(-1) != entries.size() || files.size() != entries.size())
        invalid("Bridge VFS response has an invalid profile, count or file list");
    checkSnapshot(reply.value("snapshot").toObject(), target, profilePath);
    bounded(reply);
    bool limited = false;
    for (qsizetype i = 0; i < files.size(); ++i) {
        const auto file = files.at(i).toObject(), pin = entries.at(i).toObject();
        const auto status = file.value("status");
        if (!exact(file, {"path", "status", "winner", "origins", "real", "archive", "sha256"}) ||
            file.value("path") != pin.value("path"))
            invalid("Bridge VFS returned a missing, malformed or out-of-order row");
        const auto origins = file.value("origins").toArray();
        if (pin.value("absent") == true) {
            if (status != "not-found" || !file.value("origins").isArray() || !origins.isEmpty() ||
                !file.value("winner").isNull() || !file.value("real").isNull() ||
                !file.value("archive").isNull() || !file.value("sha256").isNull())
                throw std::runtime_error(("Bridge VFS did not prove the path unmapped: " +
                                          pin.value("path").toString()).toStdString());
            continue;
        }
        if (origins.isEmpty() || origins.size() > 4096 || origins.first() != file.value("winner"))
            invalid("Bridge VFS winner or origins are unavailable");
        for (const auto& item : origins) if (!printable(item, 1024)) invalid("Invalid VFS origin");
        if (!file.value("archive").isNull() || absolutePath(file.value("real")) != pin.value("real").toString())
            invalid("Bridge VFS physical winner differs from the pin");
        if (status == "byte-limit" && file.value("sha256").isNull()) limited = true;
        else if (status != "verified" || file.value("sha256") != pin.value("sha256"))
            invalid("Bridge VFS did not verify the pinned loose file");
    }
    if (reply.value("complete").toBool() == limited) invalid("Contradictory VFS completion flag");
    return !limited;
}

QJsonArray portion(const QJsonArray& rows, qsizetype start, qsizetype stop) {
    QJsonArray result;
    for (auto i = start; i < stop; ++i) result.append(rows.at(i));
    return result;
}

void checkMapping(const QJsonObject& reply, const QJsonObject& origin, qsizetype start) {
    if (reply.value("snapshot") != origin.value("snapshot"))
        invalid("Bridge VFS profile, order or mutation generation changed between batches");
    const auto current = reply.value("files").toArray(), original = origin.value("files").toArray();
    for (qsizetype i = 0; i < current.size(); ++i) {
        const auto file = current.at(i).toObject(), previous = original.at(i + start).toObject();
        for (const auto key : {"winner", "origins", "real", "archive"})
            if (file.value(key) != previous.value(key)) invalid("Bridge VFS winner changed between batches");
    }
}
}

QString dataPath(const QJsonValue& value) {
    auto path = value.toString().replace('\\', '/');
    if (path.isEmpty() || path.toUtf8().size() > pathByteLimit) invalid("Expected a Data-relative path");
    for (const auto& part : path.split('/'))
        if (!validPart(part)) invalid("Expected a Data-relative path");
    return path;
}

QString absolutePath(const QJsonValue& value) {
    // Textual comparison only. Never open an observed or pinned path.
    auto path = value.toString().replace('/', '\\');
    if (path.isEmpty() || path.size() >= 32767) invalid("Expected an absolute Windows path");
    if (path.startsWith("\\\\?\\UNC\\", Qt::CaseInsensitive)) path = "\\\\" + path.mid(8);
    else if (path.startsWith("\\\\?\\")) path = path.mid(4);
    qsizetype first = 3;
    if (path.startsWith("\\\\")) {
        first = 2;
        const auto end = path.indexOf('\\', path.indexOf('\\', 2) + 1);
        if (end <= 3) invalid("Invalid UNC path");
        if (end == path.size() - 1) {
            for (const auto& part : path.mid(2, end - 2).split('\\'))
                if (!validPart(part)) invalid("Invalid UNC path");
            return path.toLower();
        }
    } else if (path.size() < 3 || !QStringView(u"abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ").contains(path[0]) ||
               path[1] != ':' || path[2] != '\\') invalid("Expected an absolute Windows path");
    if (path.size() != first)
        for (const auto& part : path.mid(first).split('\\'))
            if (!validPart(part)) invalid("Ambiguous physical VFS path");
    return path.toLower();
}

QJsonObject normalize(const QJsonObject& pin) {
    const auto path = dataPath(pin.value("path"));
    if (exact(pin, {"path", "absent"}) && pin.value("absent") == true) return {{"path", path}, {"absent", true}};
    if (exact(pin, {"path", "real", "sha256"}) && sha(pin.value("sha256")))
        return {{"path", path}, {"real", absolutePath(pin.value("real"))}, {"sha256", pin.value("sha256")}};
    invalid("Bridge VFS entry requires a path, physical winner and SHA-256, or absent=true");
}

QJsonObject verify(const QJsonArray& pins, const QJsonObject& target, const QString& profilePath, const Read& read) {
    if (!printable(target.value("expectedServerBootId"), 128) || !printable(target.value("expectedInstance"), 256) ||
        !printable(target.value("expectedProfile"), 256) || !validPart(target.value("expectedProfile").toString()))
        invalid("VFS observation requires an exact owned Bridge boot, instance and profile");
    auto request = [&](const QJsonArray& entries) {
        QJsonArray paths;
        for (const auto& pin : entries) paths.append(pin.toObject().value("path"));
        auto body = target;
        body.insert("paths", paths);
        return read("vfs/verify", body);
    };
    const auto origin = request(pins);
    if (validated(origin, pins, target, profilePath)) return {{"entries", pins}, {"observation", origin}};

    struct Batch { qsizetype start; QJsonArray entries; QJsonObject reply; };
    QList<Batch> accepted;
    auto split = [&](auto&& self, qsizetype start, qsizetype end) -> void {
        if (end - start < 2) invalid("Bridge VFS byte limit prevented verification of a single file");
        const auto mid = (start + end) / 2;
        for (const auto& [lo, hi] : {std::pair{start, mid}, std::pair{mid, end}}) {
            const auto entries = portion(pins, lo, hi);
            const auto reply = request(entries);
            const auto ok = validated(reply, entries, target, profilePath);
            checkMapping(reply, origin, lo);
            if (ok) accepted.append(Batch{lo, entries, reply});
            else self(self, lo, hi);
        }
    };
    split(split, 0, pins.size());
    QJsonArray batches;
    for (const auto& batch : std::as_const(accepted)) {
        const auto reply = request(batch.entries);
        if (!validated(reply, batch.entries, target, profilePath) || reply != batch.reply)
            invalid("Bridge VFS second pass differs from the first batch");
        checkMapping(reply, origin, batch.start);
        batches.append(QJsonObject{{"observation", batch.reply}, {"recheck", reply}});
    }
    QJsonObject proof{{"byteLimitedObservation", origin}, {"batches", batches}};
    bounded(proof);
    proof.insert("entries", pins);
    return proof;
}
}
