#include "live_fixture.h"
#include <iplugintool.h>
#include <QAction>
#include <QApplication>
#include <QDialog>
#include <QComboBox>
#include <QJsonArray>
#include <QElapsedTimer>
#include <QDateTime>
#include <QLabel>
#include <QLineEdit>
#include <QMenu>
#include <QPlainTextEdit>
#include <QTimer>
#include <QProgressBar>
#include <QTreeWidget>

// This test-only witness never opens a port or drives another window. It is
// enabled only on a dedicated fixture, observes the real menu and allows only the benign test tool.
class NativeWitness final : public MOBase::IPluginTool {
    Q_OBJECT
    Q_PLUGIN_METADATA(IID "com.tannin.ModOrganizer.PluginTool/1.0")
    Q_INTERFACES(MOBase::IPlugin MOBase::IPluginTool)
    QString root;
    QTimer timer;
    QElapsedTimer watch;
    int ticks = 0, worst = 0, runs = 0, stage = 0;
    bool sawDialog = false;
    QJsonObject state;
    int fwShown = 0, fwActivated = 0, fwVisible = 0;

    bool eventFilter(QObject* object, QEvent* event) override {
        if (event->type() != QEvent::Show && event->type() != QEvent::WindowActivate) return false;
        auto* dialog = qobject_cast<QDialog*>(object);
        if (!dialog || QByteArray(dialog->metaObject()->className()) != "FileWatchdogWindow") return false;
        if (event->type() == QEvent::WindowActivate) ++fwActivated;
        else {
            ++fwShown;
            if (!dialog->testAttribute(Qt::WA_DontShowOnScreen) ||
                !dialog->testAttribute(Qt::WA_ShowWithoutActivating)) ++fwVisible;
        }
        live::save(root + "/watchdog-window.json", {{"commands",fwShown},{"activated",fwActivated},{"onscreen",fwVisible}});
        return false;
    }

    void inspect(MOBase::IOrganizer& host, QMainWindow* main) {
        ++ticks;
        const auto elapsed = int(watch.restart());
        if (elapsed > worst) {
            worst = elapsed;
            state["worstAt"] = QDateTime::currentMSecsSinceEpoch();
            state["worstStage"] = stage;
        }
        if (!live::fixture(host, root) || !main->isEnabled() || QApplication::activeModalWidget() ||
            QApplication::activePopupWidget()) return;
        auto* dialog = main->findChild<QDialog*>("ProfileAnalysis");
        if (dialog) sawDialog = true;
        if (stage == 0) {
            const auto tool = main->findChild<QAction*>("actionTool");
            if (!tool || !tool->menu()) return;
            QMetaObject::invokeMethod(tool->menu(), "aboutToShow", Qt::DirectConnection);
            stage = 1;
            return;
        }
        if (stage == 1) {
            auto* tool = main->findChild<QAction*>("actionTool");
            if (!tool || !tool->menu()) return;
            QList<QAction*> matches;
            bool bridge = false;
            for (auto* item : tool->menu()->actions()) {
                bridge |= item->isEnabled() && item->text() == "MO2 ApI Bridge";
                if (item->isEnabled() && item->text().startsWith("Research")) matches << item;
            }
            if (matches.size() == 1) state["menu"] = matches.first()->text();
            state["bridge"] = bridge;
            state["installer"] = main->findChildren<QObject*>("mo2aibridge.selected-install.v1",Qt::FindDirectChildrenOnly).size() == 1;
            state["pid"] = QCoreApplication::applicationPid();
            state["base"] = root;
            state["qt"] = qVersion();
            state["mo2"] = host.appVersion().canonicalString();
            if (!QFileInfo::exists(root + "/ready.json")) live::save(root + "/ready.json", state);
            QFile file(root + "/menu.json");
            if (!file.open(QIODevice::ReadOnly) || file.size() > 1024) return;
            const auto input = QJsonDocument::fromJson(file.readAll()).object();
            if (input["pid"] != state["pid"] || input["action"] != "check" || matches.size() != 1) return;
            stage = 2;
            state["silent"] = !sawDialog;
            matches.first()->trigger();
            return;
        }
        if (stage == 2 && dialog && dialog->isVisible()) {
            auto* status = dialog->findChild<QLabel*>("summary");
            auto* identity = dialog->findChild<QLabel*>("identity");
            auto* count = dialog->findChild<QLabel*>("count");
            auto* table = dialog->findChild<QTreeWidget*>("findings");
            auto* detail = dialog->findChild<QPlainTextEdit*>("evidence");
            auto* search = dialog->findChild<QLineEdit*>();
            if (!(status && identity && count && table && detail && search)) return;
            if (count->text().isEmpty() && dialog->findChild<QProgressBar*>()->isVisible()) return;
            state["identity"] = identity->text();
            state["summary"] = status->text();
            state["count"] = count->text();
            state["rows"] = table->topLevelItemCount();
            if (auto* item = table->currentItem()) {
                state["subject"] = item->text(1);
                state["rule"] = item->text(2);
                state["evidence"] = item->text(3);
                state["details"] = detail->toPlainText();
                search->setText(item->text(2));
                state["filtered"] = count->text();
                if (QFileInfo::exists(root + "/mods/Lower/ParallaxGen_Diff.json")) {
                    auto* selector = dialog->findChild<QComboBox*>("models");
                    QJsonArray found;
                    for (const char* term : {"alpha.nif", "тест.nif"}) {
                        search->setText(QString::fromUtf8(term));
                        if (selector && selector->isVisible())
                            found.append(QJsonObject{{"count",selector->count()}, {"selected",selector->currentText()},
                                                     {"details",detail->toPlainText()}});
                    }
                    state["pg"] = found;
                }
                search->clear();
            }
            stage = 3;
            dialog->reject();
        } else if (stage == 3 && !dialog) {
            state["ticks"] = ticks;
            state["worstMs"] = worst;
            state["programs"] = runs;
            if (live::save(root + "/ui.json", state)) stage = 4;
        }
    }
public:
    bool init(MOBase::IOrganizer* organizer) override {
        root = live::canonical(qEnvironmentVariable("MO2_BRIDGE_PROBE_ROOT"));
        if (!organizer || (!root.endsWith("/native-test-se") && !root.endsWith("/native-test-vr")) ||
            root != live::canonical(QCoreApplication::applicationDirPath())) return false;
        if (!organizer->onAboutToRun([this, organizer](const QString& path) {
            ++runs;
            const auto sample = root + "/bridge-probe.exe";
            const auto job = QFileInfo(root).absolutePath();
            const bool ordinary = live::fixture(*organizer, root);
            if (ordinary && live::canonical(path) == sample) return true;
            if (!job.contains("/target/host-check/") || !QFileInfo::exists(job + "/test-loader-only") ||
                !(organizer->profileName().startsWith("Autotest-") ||
                  (ordinary && QFileInfo::exists(job + "/test-fw-ordinary")))) return false;
            const auto expected = job + "/game-copy/" +
                (root.endsWith("-se") ? "skse64_loader.exe" : "sksevr_loader.exe");
            if (QDir::fromNativeSeparators(path).compare(expected, Qt::CaseInsensitive) || live::canonical(sample) != sample)
                return false;
            const auto input = QFileInfo::exists(expected) ? expected : root + "/mods/Lower/Root/sksevr_loader.exe";
            if (live::canonical(input) != input) return false;
            QFile original(sample), standIn(input);
            return original.open(QIODevice::ReadOnly) && standIn.open(QIODevice::ReadOnly) &&
                original.size() > 0 && original.size() < 1048576 && original.size() == standIn.size() &&
                original.readAll() == standIn.readAll();
        })) return false;
        return organizer->onUserInterfaceInitialized([this, organizer](QMainWindow* main) {
            if (!main || !live::fixture(*organizer, root)) return;
            qApp->installEventFilter(this);
            connect(&timer, &QTimer::timeout, main, [=, this] { inspect(*organizer, main); });
            watch.start();
            timer.start(30);
        });
    }
    QString name() const override { return "Bridge Standalone Witness"; }
    QString author() const override { return "Vhodnoylogin"; }
    MOBase::VersionInfo version() const override { return {0, 0, 1}; }
    QString description() const override { return "Isolated fixture only"; }
    QString displayName() const override { return name(); }
    QString tooltip() const override { return description(); }
    QIcon icon() const override { return {}; }
    QList<MOBase::PluginSetting> settings() const override { return {}; }
    void display() const noexcept override {}
};
#include "witness.moc"
