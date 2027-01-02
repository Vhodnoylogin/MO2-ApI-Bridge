#include "environment_input.h"
#include "skyrim_executables.h"
#include "host_files.h"
#include <QCoreApplication>
#include <QJsonDocument>
#include <QSettings>
#include <iostream>
#include <string>

using namespace bridge::environment;

namespace {
QJsonObject check(const QJsonObject& request) {
    const auto base = research::localPath(request.value("base").toString());
    const auto profile = request.value("profile").toString();
    const auto runtime = request.value("runtime").toString("se");
    Lease lease{"test", request.value("source").toString(profile), runtime};
    Layout layout;
    layout.game = research::localPath(request.value("game").toString());
    layout.gameId = lease.vr() ? "SkyrimVR" : "SkyrimSE";
    layout.loaderName = lease.vr() ? bridge::skyrim::VR.loader : bridge::skyrim::SE.loader;
    layout.profiles = join(base, "profiles");
    layout.profile = profile;
    layout.hostExe = join(base, "ModOrganizer.exe");
    layout.plugins = join(base, "plugins");
    layout.mods = join(base, "mods");
    layout.overwrite = join(base, "overwrite");
    layout.managers = request.value("managers").toObject();
    layout.enabled = active(layout, profile);
    layout.menu.game = layout.game;
    layout.menu.profile = profile;
    layout.menu.instance = join(base, "ModOrganizer.ini");
    layout.menu.settings = join(profilePath(layout, profile), "settings.ini");
    layout.menu.menu.emplace();
    for (const auto& item : layout.menu.read().value("programs").toArray()) {
        const auto row = item.toObject();
        if (!row.value("hidden").toBool()) layout.menu.menu->append(row.value("title").toString());
    }
    if (request.value("package").toBool()) return scan(join(layout.plugins, "rootbuilder"), Kind::Plugin).evidence();
    return inspect(layout, lease).evidence;
}
}
int main(int argc, char** argv) {
    QCoreApplication app(argc, argv);
    std::string line;
    while (std::getline(std::cin, line)) {
        QJsonObject result;
        try { result = check(parseObject(QByteArray::fromStdString(line))); }
        catch (const std::exception& e) { result.insert("error", QString::fromUtf8(e.what())); }
        std::cout << QJsonDocument(result).toJson(QJsonDocument::Compact).constData() << std::endl;
    }
}
