#include "runtime_paths.h"
#include "host_config.h"
#include <QDir>
#include <QFileInfo>
#include <stdexcept>

namespace bridge::runtime {
namespace {
using namespace research;

LocalFolder directory(const LocalFolder& parent, const QString& name, bool create) {
    auto child = parent.child(name);
    if (!child.exists() && create) {
        // Another reader may have created this shared category in parallel.
        if (!parent.exists()) throw std::runtime_error("Missing runtime parent");
        QDir(parent.path()).mkdir(name);
        child = parent.child(name);
        if (!child.exists()) throw std::runtime_error("Cannot create Bridge runtime directory");
    }
    return child;
}

bool overlaps(const QString& first, const QString& second) {
    const auto a = QDir::fromNativeSeparators(first).toCaseFolded() + '/';
    const auto b = QDir::fromNativeSeparators(second).toCaseFolded() + '/';
    return a.startsWith(b) || b.startsWith(a);
}
}

QString pluginRoot() { return research::localPath(QFileInfo(modulePath()).absolutePath()); }

void checkDestination(const QString& directory, const QString& plugins, const QJsonObject& roots) {
    if (overlaps(directory, plugins)) throw std::runtime_error("Bridge data overlaps the plugin installation");
    for (auto key : {"game", "profiles", "mods", "overwrite", "downloads"}) {
        const auto folder = roots.value(key).toString();
        if (!folder.isEmpty() && overlaps(directory, research::localPath(folder)))
            throw std::runtime_error("Bridge data overlaps game or manager content");
    }
}

research::LocalFolder storage(const QString& plugins, bool create, const QJsonObject& roots) {
    const auto source = research::localPath(plugins);
    const research::LocalFolder installation(source);
    if (!installation.exists()) throw std::runtime_error("Missing Bridge plugin directory");
    const research::LocalFolder base(research::localPath(QFileInfo(source).absolutePath()));
    const auto home = base.child("runtime").child("MO2ApIBridge").path();
    checkDestination(home, source, roots);
    return directory(directory(base, "runtime", create), "MO2ApIBridge", create);
}

research::LocalFolder area(const QString& name) {
    return directory(storage(pluginRoot(), true), name, true);
}
}
