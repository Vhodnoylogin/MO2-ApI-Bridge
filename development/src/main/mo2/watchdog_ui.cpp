#include "watchdog.h"
#include <QAction>
#include <QApplication>
#include <QDialog>
#include <QMainWindow>
#include <QMenu>
#include <QPointer>
#include <QPushButton>
#include <QTextBrowser>
#include <QTimer>
#include <QTabWidget>

namespace bridge::environment::watchdog {
namespace {
// MO2 2.5.2 doesn't publish the finished binary for an asynchronous
// IOrganizer launch. Use the two FW 4.3.1 tool commands which call its
// original sorters with the plugin's own operation lock. Never manufacture
// an onFinishedRun event (it would affect unrelated managers as well).
class Dialog final : public QObject {
    Files& files;
    std::function<void()> guard;
    const QWidgetList previous = QApplication::topLevelWidgets();
    QPointer<QDialog> own;
    bool scheduled = false;
    std::exception_ptr failure;

    void execute() {
        require(own && own == QApplication::activeModalWidget() &&
                own->testAttribute(Qt::WA_DontShowOnScreen) &&
                QByteArray(own->metaObject()->className()) == "FileWatchdogWindow",
                "Unrecognized File Watchdog window");
        auto* page = own->findChild<QTabWidget*>();
        require(page && page->currentIndex() == 0 && page->tabText(0) == "File Watchdog",
                "File Watchdog manager not on the routes page");
        auto* routes = page->widget(0);
        const auto status = routes->findChildren<QTextBrowser*>();
        require(status.size() == 1 && status.first()->toPlainText().startsWith(
                "Using MO2 profile: " + files.host.profile + '\n'), "File Watchdog opened another profile");
        const auto button = [routes](const QString& name, const QString& tip) {
            QList<QPushButton*> found;
            for (auto* item : routes->findChildren<QPushButton*>())
                if (item->text() == name && item->toolTip().startsWith(tip) && item->isEnabled()) found << item;
            require(found.size() == 1, "Cannot identify File Watchdog command: " + name);
            return found.first();
        };
        auto* staging = button("Sort staging", "After the game: move staging files");
        auto* cleanup = button("Clean OW", "After a game run: move known FW output");
        guard();
        receipt = files.sort([&](bool runtime) {
            guard();
            require(own && QApplication::activeModalWidget() == own, "File Watchdog lost its dialog");
            (runtime ? staging : cleanup)->click();
            guard();
            const auto report = status.first()->toPlainText();
            require(report.startsWith("Moved "), "File Watchdog did not confirm sorting: " + report.left(512));
        });
    }
    bool eventFilter(QObject* object, QEvent* event) override {
        if (scheduled || (event->type() != QEvent::Polish && event->type() != QEvent::Show)) return false;
        auto* dialog = qobject_cast<QDialog*>(object);
        if (!dialog || !dialog->isWindow() || dialog->parentWidget() || previous.contains(dialog) ||
            dialog->windowTitle() != QStringLiteral("File Watchdog — Route Manager") ||
            (own && own != dialog)) return false;
        own = dialog;
        own->setAttribute(Qt::WA_DontShowOnScreen);
        own->setAttribute(Qt::WA_ShowWithoutActivating);
        if (event->type() == QEvent::Show) {
            scheduled = true;
            QTimer::singleShot(0, this, [this] {
                try { execute(); }
                catch (...) { failure = std::current_exception(); }
                if (own) own->reject();
            });
        }
        return false;
    }
public:
    QJsonObject receipt;
    Dialog(Files& inputs, const std::function<void()>& check) : files(inputs), guard(check) {}
    void dispatch(QMainWindow* main, QAction* action) {
        qApp->installEventFilter(this);
        action->trigger();
        // MainWindow::registerPluginTool uses a queued connection. Deliver
        // just this receiver's metacalls, including the modal exec above.
        QCoreApplication::sendPostedEvents(main, QEvent::MetaCall);
        qApp->removeEventFilter(this);
        if (failure) std::rethrow_exception(failure);
        require(scheduled && receipt.value("verified") == true, "File Watchdog did not complete its command");
    }
};
}

QJsonObject invoke(QMainWindow* main, Files& files, const std::function<void()>& check) {
    require(main && main->isEnabled() && !QApplication::activeModalWidget() && !QApplication::activePopupWidget(),
            "MO2 is not ready to sort output");
    auto* tool = main->findChild<QAction*>("actionTool");
    require(tool && tool->menu() && QMetaObject::invokeMethod(tool->menu(), "aboutToShow", Qt::DirectConnection),
            "MO2 tools menu unavailable");
    QList<QAction*> matches;
    for (auto* item : tool->menu()->actions())
        if (item->isEnabled() && item->text() == "File Watchdog" &&
            item->toolTip() == "Inspect, create, recover, or unlink narrow FW output routes") matches << item;
    require(matches.size() == 1, "Expected one File Watchdog 4.3.1 tool");
    check();
    Dialog route(files, check);
    route.dispatch(main, matches.first());
    return route.receipt;
}
}
