#include "files.h"

namespace vortex {
Tree Evidence::scan(const QString& root, bool gameRoot) {
    LocalFolder base(root);
    Tree result{root};
    if (!base.exists()) return result;
    result.identity = base.id();
    result.exists = true;
    struct Frame { LocalFolder folder; QString prefix; };
    QList<Frame> pending{{base,{}}};
    while (!pending.isEmpty()) {
        const auto frame = pending.takeLast();
        check(!deadline.hasExpired(), "File observation expired");
        for (const auto& entry : frame.folder.entries()) {
            check(++count <= 1000000, "Inventory limit exceeded");
            const auto name = frame.prefix + entry.name;
            const auto key = folded(name);
            if (gameRoot && key == "data") continue;
            check(!entry.redirected && validPart(entry.name), "Redirected or invalid input: " + name);
            if (entry.directory) {
                check(name.count('/') < 64, "Directory depth exceeded");
                pending.append({frame.folder.child(entry.name), name + '/'});
                continue;
            }
            check(!result.files.contains(key), "Ambiguous path: " + name);
            const auto stamp = frame.folder.stamp(entry.name);
            check(stamp.regular && stamp.size == entry.size && stamp.modified == entry.modified,
                  "Input changed during enumeration: " + name);
            result.files.insert(key, {name,stamp});
        }
    }
    return result;
}

const Tree& Evidence::read(const QString& root, bool gameRoot) {
    auto cached = trees.constFind(root);
    if (cached != trees.cend()) {
        check(gameRoots.contains(root) == gameRoot, "Conflicting destination roots");
        return *cached;
    }
    if (gameRoot) gameRoots.insert(root);
    return *trees.insert(root, scan(root,gameRoot));
}

QString Evidence::hash(const Tree& tree, const Entry& file) {
    const auto& s = file.stamp;
    const auto key = QString::number(s.id.volume) + '/' + QString::number(s.id.file) + '/' +
        QString::number(s.created) + '/' + QString::number(s.modified) + '/' + QString::number(s.size);
    auto cached = hashes.constFind(key);
    if (cached != hashes.cend()) return *cached;
    auto path = tree.path;
    for (const auto& part : file.relative.split('/')) path = childPath(path, part);
    const auto digest = verifiedDigest(path, s, deadline);
    hashes.insert(key, digest);
    return digest;
}

void Evidence::verify() {
    count = 0;
    for (const auto& tree : std::as_const(trees))
        check(scan(tree.path,gameRoots.contains(tree.path)) == tree, "Inventory changed during inspection");
}
}
