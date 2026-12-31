#include "observation.h"
#include "reader_version.h"
#include "local_input.h"
#include "text.h"
#include <QElapsedTimer>
#include <QSet>
#include <QUrl>
#include <stdexcept>

namespace research {
namespace {
QJsonArray selection(const QJsonObject& request) {
    const bool pins = request.contains("pins"), paths = request.contains("paths");
    if (!pins && !paths) return {};
    if (pins && paths) throw std::runtime_error("Select paths or pins");
    const auto items = request.value(pins ? "pins" : "paths").toArray();
    if (items.isEmpty() || items.size() > pathCountLimit) throw std::runtime_error("Expected 1 to 256 paths");
    QSet<QString> seen;
    QJsonArray rows;
    for (const auto& item : items) {
        const auto entry = pins ? proof::normalize(item.toObject()) : QJsonObject{};
        const auto path = pins ? entry.value("path").toString() : proof::dataPath(item);
        const auto key = folded(path);
        if (seen.contains(key)) {
            if (pins) throw std::runtime_error("Duplicate VFS pin");
            continue;
        }
        seen.insert(key);
        rows.append(pins ? QJsonValue(entry) : QJsonValue(path));
    }
    return rows;
}

QJsonObject differences(const QJsonObject& record, const QJsonObject& snapshot) {
    auto compare = [&snapshot](const QString& kind, const QJsonArray& rows) {
        const auto values = snapshot.value(kind + 's');
        if (!values.isArray()) throw std::runtime_error("Incomplete activation snapshot");
        QHash<QString, bool> actual;
        const auto entries = values.toArray();
        for (const auto& entry : entries) {
            const auto item = entry.toObject();
            const auto name = item.value(kind).toString();
            if (name.isEmpty() || !item.value("active").isBool()) throw std::runtime_error("Invalid activation state");
            actual.insert(folded(name), item.value("active").toBool());
        }
        QJsonArray diff;
        for (const auto& entry : rows) {
            const auto item = entry.toObject();
            const auto mod = kind == "mod";
            const auto name = item.value(mod ? "name" : "plugin").toString(), key = folded(name);
            const auto state = item.value(mod ? "marker" : "state").toString();
            if (mod ? ((state != "+" && state != "-") || key.endsWith("_separator")) : state == "unknown") continue;
            const bool value = mod ? state == "+" : (state == "starred" || state == "implicit");
            const auto it = actual.constFind(key);
            QJsonValue observed = QJsonValue::Null;
            if (it != actual.cend()) observed = *it;
            if (observed != value) diff.append(QJsonObject{{kind, name}, {"saved", value}, {"observed", observed}});
        }
        return diff;
    };
    const auto mods = record.value("documents").toObject().value("modlist.txt").toObject().value("rows").toArray();
    return {{"mods", compare("mod", mods)}, {"plugins", compare("plugin", record.value("plugins").toArray())}};
}

QJsonObject profileEvents(QJsonObject row) {
    row.remove("downloadActivity");
    if (row.contains("profileCursor")) row.insert("cursor", row.value("profileCursor"));
    return row;
}

QString encoded(const QJsonValue& value) {
    return QString::fromLatin1(QUrl::toPercentEncoding(value.toString()).replace("%20", "+"));
}
}

QJsonObject observe(const QJsonObject& saved, const QJsonObject& request, const Read& read) {
    const auto profile = request.value("profile").toString();
    const auto list = saved.value("profiles").toArray();
    if (profile.isEmpty() || list.size() != 1 || list.first().toObject().value("profile") != profile)
        throw std::runtime_error("Expected one matching saved profile");
    const auto record = list.first().toObject();
    const auto rows = selection(request);
    const auto session = read("session", QJsonValue::Null);
    const auto start = read("events", QJsonValue::Null);
    const auto ping = read("ping", QJsonValue::Null);
    const auto paths = saved.value("paths").toObject();
    const auto game = saved.value("game").toString();
    const auto boot = session.value("serverBootId"), instance = session.value("instanceId");
    if (boot.toString().isEmpty() || instance.toString().isEmpty() ||
        ping.value("ok") != true || ping.value("busyKnown") != true || !ping.value("busy").isNull() ||
        (game == "Skyrim Special Edition" && ping.value("game") != "SkyrimSE") ||
        (game == "Skyrim VR" && ping.value("game") != "SkyrimVR") || ping.value("profile") != profile ||
        proof::absolutePath(session.value("profilesPath")) != proof::absolutePath(paths.value("profiles")) ||
        proof::absolutePath(ping.value("modsPath")) != proof::absolutePath(paths.value("mods")) ||
        proof::absolutePath(ping.value("overwrite")) != proof::absolutePath(paths.value("overwrite")) ||
        start.value("serverBootId") != boot || start.value("mutation").toObject().value("active") != false)
        throw std::runtime_error("Expected the same idle instance and active profile");
    const QJsonObject target{{"expectedServerBootId", boot}, {"expectedInstance", instance}, {"expectedProfile", profile}};
    const auto route = "snapshot?expectedServerBootId=" + encoded(boot) + "&expectedInstance=" + encoded(instance) +
                       "&expectedProfile=" + encoded(profile);
    const auto snapshot = read(route, QJsonValue::Null);
    if (snapshot.value("profile") != profile || snapshot.value("instanceId") != instance)
        throw std::runtime_error("Unexpected snapshot identity");
    const auto caps = session.value("capabilities").toObject();
    const auto limit = caps.contains("vfsBatchPathLimit") ? caps.value("vfsBatchPathLimit").toInt() : 128;
    if (!rows.isEmpty() && (caps.value("vfsBatchVerification") != true || limit < 1 || limit > pathCountLimit))
        throw std::runtime_error("Invalid Bridge VFS batch path limit or capability");
    bool complete = record.value("complete").toBool();
    auto size = qMin(32, limit);
    QJsonArray files, proofs;
    QJsonObject identity;
    const auto profilePath = proof::absolutePath(childPath(paths.value("profiles").toString(), profile));
    for (qsizetype offset = 0; offset < rows.size();) {
        QJsonArray batch;
        const auto stop = qMin(rows.size(), offset + size);
        for (; offset < stop; ++offset) batch.append(rows.at(offset));
        QElapsedTimer elapsed;
        elapsed.start();
        if (request.contains("pins")) {
            const auto verified = proof::verify(batch, target, profilePath, read);
            const auto first = verified.value(verified.contains("observation") ? "observation" : "byteLimitedObservation");
            const auto current = first.toObject().value("snapshot").toObject()
                .value("observations").toObject().value("before").toObject();
            if (!identity.isEmpty() && identity != current)
                throw std::runtime_error("VFS observation changed between batches");
            identity = current;
            proofs.append(verified);
        } else {
            auto body = target;
            body.insert("paths", batch);
            const auto reply = read("vfs/lookup", body);
            const auto observed = reply.value("files").toArray();
            if (reply.value("profile") != profile || reply.value("count").toInteger(-1) != batch.size() ||
                observed.size() != batch.size() || reply.value("mappingRechecked") != false)
                throw std::runtime_error("Unexpected VFS observation");
            complete = complete && reply.value("complete") == true;
            for (qsizetype i = 0; i < batch.size(); ++i) {
                if (observed.at(i).toObject().value("path") != batch.at(i))
                    throw std::runtime_error("Out-of-order VFS lookup");
                files.append(observed.at(i));
            }
        }
        const auto ns = elapsed.nsecsElapsed();
        if (ns > 150000000) size = qMax(1, size / 2);
        else if (ns < 50000000) size = qMin(limit, size * 2);
    }
    if (snapshot != read(route, QJsonValue::Null) ||
        profileEvents(start) != profileEvents(read("events", QJsonValue::Null)))
        throw std::runtime_error("Snapshot, event cursor, boot or mutation changed. Discard the observation.");
    return {{"schema", "mo2-bridge/observed/1"}, {"source", "observed"}, {"atomic", false}, {"events", start},
            {"snapshot", snapshot}, {"activationDifferences", differences(record, snapshot)},
            {"files", files}, {"verification", proofs}, {"complete", complete}};
}
}
