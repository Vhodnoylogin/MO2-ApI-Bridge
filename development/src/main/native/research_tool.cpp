#include "native_module.h"
#include <iplugintool.h>
#include <imoinfo.h>
#include <QAction>
#include <QApplication>
#include <QStyle>

// No HTTP server, second analysis engine or C++ object ownership across DLLs.
// MO2's menu invokes the action registered on its window by the parent plugin.
class ResearchTool final : public MOBase::IPluginTool {
    Q_OBJECT
    Q_PLUGIN_METADATA(IID "com.tannin.ModOrganizer.PluginTool/1.0")
    Q_INTERFACES(MOBase::IPlugin MOBase::IPluginTool)
    bridge::Catalog catalog = bridge::hostCatalog();
public:
    bool init(MOBase::IOrganizer* host) override {
        if (!host) return false;
        try {
            if (!bridge::nativeLayout(bridge::dataDirectory())) return false;
            catalog = bridge::hostCatalog(host->pluginSetting(master(), "language").toString());
            return true;
        } catch (...) { return false; }
    }
    QString name() const override { return master() + " Research"; }
    QString master() const override { return bridge::PluginName; }
    QString author() const override { return "Vhodnoylogin"; }
    MOBase::VersionInfo version() const override { return bridge::moduleVersion(); }
    QString description() const override { return catalog("research.description"); }
    QString displayName() const override { return catalog("research.title"); }
    QString tooltip() const override { return description(); }
    QIcon icon() const override { return QApplication::style()->standardIcon(QStyle::SP_FileDialogDetailedView); }
    QList<MOBase::PluginSetting> settings() const override { return {}; }
    void display() const noexcept override {
        if (!parentWidget()) return;
        auto* action = parentWidget()->findChild<QAction*>(bridge::AnalysisAction, Qt::FindDirectChildrenOnly);
        if (action) action->trigger();
        else qWarning() << name() << "Bridge menu action is unavailable";
    }
};
#include "research_tool.moc"
