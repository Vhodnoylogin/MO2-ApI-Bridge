#include "host_controller.h"
#include <iplugintool.h>
#include <imoinfo.h>
#include "native_module.h"

class BridgeTool final : public MOBase::IPluginTool {
    Q_OBJECT
    Q_PLUGIN_METADATA(IID "com.tannin.ModOrganizer.PluginTool/1.0")
    Q_INTERFACES(MOBase::IPlugin MOBase::IPluginTool)
    bridge::Catalog catalog = bridge::hostCatalog();
    bridge::HostController* controller = nullptr;
public:
    bool init(MOBase::IOrganizer* host) override {
        if (!host || controller) return false;
        try {
            if (!bridge::nativeLayout(bridge::dataDirectory()))
                throw std::runtime_error("Remove the previous Python plugin before enabling native Bridge");
            catalog = bridge::hostCatalog(host->pluginSetting(name(), "language").toString());
            controller = new bridge::HostController(*host, catalog, this);
            return true;
        } catch (const std::exception& e) { qWarning() << name() << e.what(); }
        catch (...) { qWarning() << name() << "initialization failed"; }
        return false;
    }
    QString name() const override { return bridge::PluginName; }
    QString author() const override { return "Vhodnoylogin"; }
    MOBase::VersionInfo version() const override { return bridge::moduleVersion(); }
    QString description() const override { return catalog("plugin.description"); }
    QString displayName() const override { return catalog("plugin.displayName"); }
    QString tooltip() const override { return catalog("plugin.tooltip"); }
    QIcon icon() const override { return {}; }
    QList<MOBase::PluginSetting> settings() const override {
        return {{"enabled", catalog("setting.enabled"), true},
                {"port", catalog("setting.port"), bridge::configuredPort()},
                {"language", catalog("setting.language"), "auto"}};
    }
    void display() const noexcept override {
        try { if (controller) controller->display(); }
        catch (...) { qWarning() << name() << "dialog unavailable"; }
    }
};
#include "bridge_tool.moc"
