#include "environment_return.h"
#include "text.h"
#include <QCryptographicHash>

namespace bridge::environment {
namespace {
using namespace research;
QString relative(QString name) {
    name.replace('\\', '/');
    require(validMember(name), "Invalid Root Builder build member");
    return name;
}
QStringList missingParents(QString path, const QStringList& original) {
    QStringList result;
    while (path.contains('/')) {
        path.truncate(path.lastIndexOf('/'));
        if (original.contains(path, Qt::CaseInsensitive)) break;
        result.append(path);
    }
    return result;
}
QMap<QString, QString> index(const QJsonObject& files) {
    QMap<QString, QString> result;
    for (const auto& name : files.keys()) {
        const auto key = folded(name);
        require(!result.contains(key), "Ambiguous build path");
        result.insert(key, name);
    }
    return result;
}
}

Deployment captureDeployment(const Layout& host, const Proof& proof) {
    Deployment receipt;
    require(!proof.cache.isEmpty() && !proof.winners.isEmpty(), "Missing Root Builder plan");
    receipt.journal = join(proof.cache, "BuildData.json");
    receipt.identity = files::stamp(receipt.journal);
    const auto raw = readFile(receipt.journal);
    receipt.sha = sha256(raw);
    const auto document = parseObject(raw);
    const auto rows = document.value("Copy").toObject();
    require(document.size() == 3 && rows.size() == proof.winners.size() &&
            document.value("Link") == QJsonObject{} && document.value("USVFS") == QJsonObject{},
            "Root Builder returned an unexpected manifest");
    for (auto it = rows.begin(); it != rows.end(); ++it) {
        const auto member = it.value().toObject();
        const auto name = relative(member.value("Relative").toString());
        const auto path = folded(name);
        const auto pin = proof.winners.value(path).toObject();
        const auto hash = member.value("Hash").toString();
        require(member.size() == 3 && !pin.isEmpty() && !receipt.copies.contains(path) &&
                path == folded(relative(it.key())) && hash.size() == 32 &&
                key(member.value("Source").toString()) == key(pin.value("source").toString()),
                "Root Builder manifest disagrees with the planned source");
        const auto stamp = files::stamp(join(host.game, name));
        require(stamp.regular && stamp.size == pin.value("size").toInteger(), "Unverified deployed file");
        receipt.copies.insert(path, {name, hash, stamp});
        for (const auto& dir : missingParents(name, proof.original.directories)) {
            const auto folder = join(host.game, dir);
            const auto id = LocalFolder(folder).id();
            require(receipt.created.value(folder, id) == id, "New root folder changed");
            receipt.created.insert(folder, id);
        }
    }
    require(receipt.identity == files::stamp(receipt.journal), "Root Builder manifest changed during dispatch");
    return receipt;
}

ReturnPlan::ReturnPlan(const Layout& host, const Lease& lease, const Proof& proof, const Deployment& receipt) {
    require(lease.vr() && !proof.winners.isEmpty() && proof.winners.size() == receipt.copies.size() &&
            receipt.journal == join(proof.cache, "BuildData.json"), "No owned Root Builder copy to return");
    auto after = scan(host.game, Kind::Game, returnBindings(host, lease, proof));
    const auto before = index(proof.original.files), actual = index(after.files);

    const auto base = join(host.plugins, "data/RootBuilder");
    auto data = scan(base, Kind::Plain);
    const auto journalName = receipt.journal.mid(base.size() + 1).replace('\\', '/');
    const auto entry = data.files.take(journalName).toObject();
    data.bytes -= entry.value("size").toInteger();
    require(entry.value("sha256") == receipt.sha &&
            proof.evidence.value("rootBuilder").toObject().value("data") == data.evidence(),
            "Root Builder journal, cache or backups changed");
    journal = std::make_unique<files::Guard>(receipt.journal, receipt.identity, receipt.sha);

    for (auto it = receipt.copies.begin(); it != receipt.copies.end(); ++it) {
        const auto& member = it.value();
        const auto path = join(host.game, member.relative);
        const auto source = proof.winners.value(it.key()).toObject();
        const auto row = after.files.take(actual.value(it.key())).toObject();
        const auto expected = source.value("sha256").toString();
        require(row.value("sha256") == expected, "Deployed file has changed: " + member.relative);
        // The manager writes an MD5 label. Ownership always also requires
        // the prepared SHA-256, original path, file ID and pinned journal.
        const auto bytes = readFile(source.value("source").toString(), 256 << 20);
        require(sha256(bytes) == expected &&
                QString::fromLatin1(QCryptographicHash::hash(bytes, QCryptographicHash::Md5).toHex()) == member.hash,
                "Copy does not match its build manifest: " + member.relative);
        Entry file{std::make_unique<files::Guard>(path, member.stamp, expected), {}};
        if (before.contains(it.key())) {
            const auto name = before.value(it.key());
            const auto backup = readFile(join(proof.cache, "Backup/" + name), 256 << 20);
            require(actual.value(it.key()) == name && proof.original.files.value(name).toObject().value("sha256") == sha256(backup),
                    "Original file or backup is not recoverable: " + name);
            after.files.insert(name, proof.original.files.value(name));
            if (sha256(backup) == expected) continue;
            file.stock = backup;
        }
        entries.push_back(std::move(file));
    }
    created = receipt.created;
    for (auto it = created.begin(); it != created.end(); ++it) {
        const auto relative = it.key().mid(host.game.size() + 1).replace('\\', '/');
        require(LocalFolder(it.key()).id() == it.value() && after.directories.removeOne(relative),
                "Cannot identify created directory");
    }
    require(after.files == proof.original.files && after.directories == proof.original.directories,
            "Unrelated changes to game root during launch");
}

void ReturnPlan::commit() {
    // Prepare and publish stock bytes before discarding any new files.
    for (auto& item : entries)
        if (item.stock) item.guard->replace(*item.stock);
    for (auto& item : entries)
        if (!item.stock) item.guard->discard();
    entries.clear();
    // A child always sorts after its parent. Only remove empty directories
    // that were absent before this launch and still have the captured ID.
    auto i = created.end();
    while (i != created.begin()) {
        --i;
        const auto& path = i.key();
        files::discardEmpty(path, i.value());
    }
    journal->discard();
}
}
