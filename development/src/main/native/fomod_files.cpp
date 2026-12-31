#include "fomod_node.h"
#include "install_paths.h"
#include "request_values.h"
#include "plugin_graph.h"
#include "text.h"
#include <algorithm>
#include <QSet>

namespace bridge::fomod {
namespace {
struct File {
    qint64 priority;
    QString src, dst;
    bool operator<(const File& other) const {
        if (priority != other.priority) return priority < other.priority;
        if (src != other.src) return unicodeLess(src,other.src);
        return unicodeLess(dst,other.dst);
    }
};
}

QJsonArray expand(const QList<const Node*>& entries, const Members& members, const QString& prefix) {
    using input::invalid;
    if (entries.size() > 5000) invalid("Too many file rules");
    const auto folders = std::count_if(entries.begin(),entries.end(),[](const Node* n) { return n->tag == "folder"; });
    if (folders * members.size() > 5'000'000) invalid("Folder expansion limit");
    QMap<QString,File> winners;
    QSet<QString> conflicts;
    int expanded = 0;
    for (const auto* node : entries) {
        const bool folder = node->tag == "folder";
        if (!folder && node->tag != "file") invalid("Unknown file rule");
        auto source = node->get("source").replace('\\','/');
        while (source.endsWith('/')) source.chop(1);
        if (install::member(source).isEmpty()) throw install::SelectionError("unsafe-source");
        auto destination = node->get("destination",source).replace('\\','/');
        if (destination.startsWith('/')) invalid("Absolute destination");
        if (!folder && destination.endsWith('/')) invalid("Ambiguous file destination");
        while (destination.endsWith('/')) destination.chop(1);
        if (!folder && destination.isEmpty()) destination = source.section('/',-1);
        bool ok = false;
        const auto priority = node->get("priority","0").toLongLong(&ok,10);
        if (!ok) invalid("Invalid file priority");
        const auto key = (prefix+source).toLower();
        auto each = [&](const QString& path, const QString& remainder) {
            if (++expanded > 50000) invalid("Selection too large");
            const auto target = install::member(destination.isEmpty() ? remainder :
                (remainder.isEmpty() ? destination : destination + '/' + remainder));
            if (target.isEmpty()) throw install::SelectionError("unsafe-destination");
            const auto id = research::folded(target);
            const auto last = winners.constFind(id);
            if (last == winners.cend() || priority > last->priority) {
                winners.insert(id,{priority,path,target});
                conflicts.remove(id);
            } else if (priority == last->priority && path != last->src) conflicts.insert(id);
        };
        if (folder) {
            const auto path = key + '/';
            auto it = members.lowerBound(path);
            if (it == members.end() || !it.key().startsWith(path)) invalid("Missing source: " + source);
            const auto depth = path.count('/');
            for (;it != members.end() && it.key().startsWith(path); ++it) each(it.value(), it.value().section('/',depth));
        } else {
            const auto hit = members.constFind(key);
            if (hit == members.cend()) invalid("Missing source: " + source);
            each(hit.value(), {});
        }
    }
    if (!conflicts.isEmpty()) invalid("Ambiguous destination: " +
        *std::min_element(conflicts.cbegin(),conflicts.cend(),unicodeLess));
    auto sorted = winners.values();
    std::sort(sorted.begin(),sorted.end());
    QJsonArray rows;
    for (const auto& item : std::as_const(sorted))
        rows.append(QJsonObject{{"source",item.src},{"destination",item.dst}});
    return install::mappings(rows);
}
}
