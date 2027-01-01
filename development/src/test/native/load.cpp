#include <iplugintool.h>
#include <iplugininstallersimple.h>
#include <QCoreApplication>
#include <QPluginLoader>
#include <QSet>

int main(int argc, char** argv) {
    QCoreApplication app(argc, argv);
    QSet<QString> names;
    for (const auto& file : app.arguments().mid(1)) {
        QPluginLoader loader(file);
        loader.setLoadHints({});
        auto object = loader.instance();
        auto plugin = qobject_cast<MOBase::IPlugin*>(object);
        if (!plugin || plugin->init(nullptr) || names.contains(plugin->name())) {
            qCritical() << file << loader.errorString();
            return 1;
        }
        names.insert(plugin->name());
        qInfo() << plugin->name() << plugin->version().canonicalString();
        if (auto tool = qobject_cast<MOBase::IPluginTool*>(object)) {
            if (tool->displayName() != plugin->name() || plugin->settings().size() != 1)
                return 2;
        } else {
            auto installer = qobject_cast<MOBase::IPluginInstallerSimple*>(object);
            if (!installer || installer->isArchiveSupported({}) ||
                !qobject_cast<MOBase::IPluginInstaller*>(object)) return 3;
        }
        if (!loader.unload()) return 4;
    }
    return names == QSet<QString>{"Bridge Probe", "Bridge Research Probe",
                                  "Bridge Installer Probe"} ? 0 : 5;
}
