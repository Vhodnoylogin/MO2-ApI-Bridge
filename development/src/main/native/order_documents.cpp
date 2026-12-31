#include "order_documents.h"
#include "text.h"
#include <QFile>
#include <QFileInfo>
#include <QUuid>
#include <stdexcept>

namespace bridge::order {
namespace {
QString persistNew(const QString& path, const QByteArray& data) {
    QFile out(path);
    if (!out.open(QIODevice::WriteOnly | QIODevice::NewOnly) || out.write(data) != data.size() || !out.flush())
        throw std::runtime_error("Cannot write plugin recovery file");
    out.close();
    if (research::readRequired(path) != data) throw std::runtime_error("Plugin recovery file mismatch");
    return path;
}
}

Document::Document(const QString& name) : path(name), identity(files::stamp(path)) {
    if (identity.size > (4 << 20)) throw std::runtime_error("Plugin list exceeds safety limit");
    sha = research::verifiedDigest(path, identity, QDeadlineTimer(10000), &raw);
}

bool Document::current() const {
    try { return research::verifiedDigest(path, identity, QDeadlineTimer(10000)) == sha; }
    catch (...) { return false; }
}
void Document::replaceable() const { files::Guard locked(path, identity, sha); }

QJsonObject Document::recovery(bool markersOnly) const {
    const research::LocalFolder root(path.section('\\', 0, -2));
    const auto unique = QUuid::createUuid().toString(QUuid::Id128);
    const auto base = markersOnly ? "plugins.txt.mo2aibridge-" + unique :
        ".mo2aibridge-order-" + unique + '-' + path.section('\\', -1);
    const auto saved = persistNew(research::childPath(root.path(), base + ".recovery"), raw);
    return fileEvidence(saved, raw);
}

QJsonObject Document::publish(const QByteArray& next, const QStringList& changes, const QJsonObject& saved) const {
    QJsonObject out{{"path", path}, {"written", false}, {"sha256Before", sha}, {"notInFile", QJsonArray{}}};
    const auto backup = path + ".bak";
    try {
        const research::LocalFolder directory(path.section('\\', 0, -2));
        if (!current()) {
            out.insert("reason", "stalePluginFile");
            return out;
        }
        if (next == raw) {
            out.insert("unchanged", true);
            out.insert("backup", QFileInfo::exists(backup) ? backup : QString{});
        } else {
            if (next.size() > (4 << 20) || !saved.contains("path") ||
                research::readRequired(saved.value("path").toString()) != raw)
                throw std::runtime_error("Missing plugin recovery data");
            files::Guard(path, identity, sha).replace(next);
            out.insert("recovery", saved);
            // A backup alias is convenient, but the unique verified recovery
            // copy remains the authority even if the alias cannot be written.
            try {
                if (research::readOptional(backup)) {
                    const Document previous(backup);
                    files::Guard(previous.path, previous.identity, previous.sha).replace(raw);
                } else persistNew(backup, raw);
                out.insert("backup", backup);
                out.insert("backupPublished", true);
            } catch (const std::exception& e) {
                out.insert("backup", saved.value("path"));
                out.insert("backupPublished", false);
                out.insert("backupError", QString::fromUtf8(e.what()));
            }
        }
        out.insert("sha256After", research::sha256(next));
        out.insert("changed", QJsonArray::fromStringList(changes));
        out.insert("written", true);
    } catch (const std::exception& e) { out.insert("error", QString::fromUtf8(e.what())); }
    return out;
}
}
