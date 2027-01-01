#include "installation.h"
#include "guarded_file.h"
#include "plugin_graph.h"
#include <QDir>
#include <algorithm>

namespace bridge::install {
namespace {
QSet<QString> names(const QString& path) {
    const auto got = disk::inventory(path,{},1);
    if (got.failures) throw Refusal("payload-inventory-unavailable","payload-inventory");
    QSet<QString> result;
    for (const auto& name : got.files) result.insert(QDir::toNativeSeparators(name.toLower()));
    if (result.size() != got.files.size()) throw Refusal("payload-inventory-ambiguous","payload-inventory");
    return result;
}

QJsonArray first(const QSet<QString>& paths, int limit) {
    auto list = paths.values();
    std::sort(list.begin(),list.end(),unicodeLess);
    return QJsonArray::fromStringList(list.mid(0,qMax(0,limit)));
}
}

Payload payload(const QString& target, const QJsonArray& manifest, int limit) {
    const research::LocalFolder root(research::localPath(target));
    if (!root.exists()) throw Refusal("target-unavailable","target");
    Payload result;
    QSet<QString> wanted;
    for (const auto& row : manifest)
        wanted.insert(QDir::toNativeSeparators(row.toObject().value("destination").toString().toLower()));
    const auto found = names(target);
    const auto missing = wanted - found, extra = found - wanted;
    result.delta = {{"expectedCount",wanted.size()},{"observedCount",found.size()},
                    {"missingCount",missing.size()},{"extraCount",extra.size()},
                    {"missing",first(missing,limit)},{"extra",first(extra,limit)}};
    if (!result.exact()) return result;
    // Never map an unchecked path from a client or an old receipt. The
    // manifest is rebuilt from the request and the current pinned source.
    for (const auto& value : manifest) {
        const auto row = value.toObject();
        const auto member = row.value("destination").toString();
        if (!research::validMember(member)) throw Refusal("invalid-destination","payload-hashes");
        const auto path = root.path() + "\\" + QDir::toNativeSeparators(member);
        const disk::ReadLock pin(path);
        if (pin.missing()) throw Refusal("payload-changed","payload-hashes");
        const auto stamp = files::stamp(path);
        if (stamp.size != row.value("bytes").toInteger(-1) ||
            research::verifiedDigest(path,stamp,QDeadlineTimer(QDeadlineTimer::Forever)) != row.value("sha256").toString()) {
            if (++result.mismatchCount <= limit) result.mismatches.append(member);
        }
    }
    result.stable = names(target) == found;
    return result;
}
}
