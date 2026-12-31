#include <iplugintool.h>
#include <iplugininstallersimple.h>
#include <QMessageBox>
#include <QThread>

namespace {
template<class Interface>
class Probe : public Interface {
public:
    bool init(MOBase::IOrganizer* host) override {
        organizer = host;
        return host != nullptr;
    }
    QString author() const override { return "Vhodnoylogin"; }
    QString description() const override { return "Bridge ABI probe (development only)"; }
    MOBase::VersionInfo version() const override { return {0, 0, 1}; }
    QList<MOBase::PluginSetting> settings() const override { return {}; }
protected:
    MOBase::IOrganizer* organizer = nullptr;
};
}

#ifdef INSTALLER
class InstallerProbe final : public Probe<MOBase::IPluginInstallerSimple> {
    Q_OBJECT
    Q_PLUGIN_METADATA(IID "com.tannin.ModOrganizer.PluginInstallerSimple/1.0")
    Q_INTERFACES(MOBase::IPlugin MOBase::IPluginInstaller MOBase::IPluginInstallerSimple)
public:
    QString name() const override { return "Bridge Installer Probe"; }
    unsigned int priority() const override { return 0; }
    bool isManualInstaller() const override { return false; }
    bool isArchiveSupported(std::shared_ptr<const MOBase::IFileTree>) const override {
        return false;
    }
    EInstallResult install(MOBase::GuessedValue<QString>&,
        std::shared_ptr<MOBase::IFileTree>&, QString&, int&) override {
        return RESULT_NOTATTEMPTED;
    }
};
#else
class ToolProbe final : public Probe<MOBase::IPluginTool> {
    Q_OBJECT
    Q_PLUGIN_METADATA(IID "com.tannin.ModOrganizer.PluginTool/1.0")
    Q_INTERFACES(MOBase::IPlugin MOBase::IPluginTool)
public:
    QString name() const override {
#ifdef RESEARCH
        return "Bridge Research Probe";
#else
        return "Bridge Probe";
#endif
    }
    QString displayName() const override { return name(); }
    QString tooltip() const override { return description(); }
    QIcon icon() const override { return {}; }
    QList<MOBase::PluginSetting> settings() const override {
        return {{"resolveMaster", "Resolve Skyrim.esm through MO2", true}};
    }
    void display() const noexcept override {
        if (!organizer || thread() != QThread::currentThread()) return;
        try {
            const auto enabled = organizer->pluginSetting(name(), "resolveMaster");
            const auto path = enabled.toBool() ? organizer->resolvePath("Skyrim.esm")
                                               : QStringLiteral("(disabled)");
            QMessageBox box(parentWidget());
            box.setWindowTitle(name());
            box.setTextFormat(Qt::PlainText);
            box.setText(organizer->profileName() + "\n" + path);
            box.exec();
        } catch (...) {
            qWarning("Bridge probe failed to read organizer state");
        }
    }
};
#endif
#include "probe.moc"
