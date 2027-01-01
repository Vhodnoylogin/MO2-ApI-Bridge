// No IOrganizer, game launch or profile initialization. Exercise only the
// UIBase methods documented for use before IPluginGame::init.
#include <iplugingame.h>
#include <QCoreApplication>
#include <QDir>
#include <QFile>
#include <QJsonArray>
#include <QJsonDocument>
#include <QJsonObject>
#include <QPluginLoader>
#include <QTemporaryDir>
#include <cstdio>

namespace {
bool marker(const QDir& folder, const QString& name) {
    if (name.isEmpty() || name.contains('/') || name.contains('\\') ||
        name.contains(':') || name.contains("..")) return false;
    QFile file(folder.filePath(name));
    return file.open(QIODevice::WriteOnly | QIODevice::NewOnly);
}
}

int main(int argc, char** argv) {
    QCoreApplication app(argc, argv);
    const auto args = app.arguments();
    if (args.size() != 4) return 1;
    QPluginLoader loader(args[1]);
    loader.setLoadHints({});
    auto* game = qobject_cast<MOBase::IPluginGame*>(loader.instance());
    if (!game) {
        qCritical() << args[1] << loader.errorString();
        return 2;
    }
    QTemporaryDir scratch(QDir::current().filePath("game-fixture-XXXXXX"));
    if (!scratch.isValid()) return 3;
    QDir root(scratch.path());
    QJsonObject report;
    try {
        game->detectGame();
        report.insert("name", game->gameName());
        report.insert("plugin", game->name());
        report.insert("variants", QJsonArray::fromStringList(game->gameVariants()));
        report.insert("installed", game->isInstalled());
        report.insert("empty", game->looksValid(root));
        if (!root.mkdir("Data") || !marker(QDir(root.filePath("Data")), args[3])) return 4;
        report.insert("masterOnly", game->looksValid(root));
        if (!marker(root, args[2])) return 5;
        report.insert("withBinary", game->looksValid(root));
        if (!QFile::remove(root.filePath("Data/" + args[3]))) return 6;
        report.insert("binaryOnly", game->looksValid(root));
        if (game->isInstalled()) {
            report.insert("realLayout", game->looksValid(game->gameDirectory()));
            report.insert("dataName", game->dataDirectory().dirName());
        }
    } catch (const std::exception& e) {
        qCritical() << e.what();
        return 7;
    }
    // Finish serialization while the plugin still owns any literal QStrings.
    const auto output = QJsonDocument(report).toJson(QJsonDocument::Compact);
    report = {};
    if (!loader.unload()) return 8;
    std::puts(output.constData());
    return 0;
}
