#include "live.h"
#include "download_monitor.h"
#include <QAction>
#include <QApplication>
#include <QCryptographicHash>
#include <QJsonArray>
#include <QJsonDocument>
#include <QMenu>
#include <QSaveFile>
#include <QUuid>

namespace {
QString canonical(const QString& path) {
    return QFileInfo(path).canonicalFilePath();
}

bool fixture(MOBase::IOrganizer& host, const QString& root) {
    return !root.isEmpty() && QFileInfo(root).fileName().startsWith("native-test-") &&
        host.profileName() == "Bridge Native" && canonical(host.basePath()) == root &&
        canonical(host.profilePath()) == root + "/profiles/Bridge Native" &&
        canonical(host.downloadsPath()) == root + "/downloads" &&
        canonical(host.modsPath()) == root + "/mods" &&
        canonical(host.overwritePath()) == root + "/overwrite";
}

bool save(const QString& path, const QJsonObject& result) {
    QSaveFile out(path);
    const auto data = QJsonDocument(result).toJson(QJsonDocument::Compact);
    return out.open(QIODevice::WriteOnly) && out.write(data) == data.size() && out.commit();
}

class Session final : public QObject {
    MOBase::IOrganizer& host;
    QMainWindow* window;
    QString root, boot;
    bridge::DownloadMonitor* monitor;
    QTimer timer;
    int step = 0;
    bool populated = false;
    QJsonObject result;

    void poll() {
        const auto status = monitor->snapshot();
        const auto path = root + "/result.json";
        if (!fixture(host, root) || !window->isEnabled() || QApplication::activeModalWidget() ||
            QApplication::activePopupWidget()) return;
        if (step == 0 && !QFileInfo::exists(path)) {
            result.insert("state", "starting");
            result.insert("downloads", status);
            save(path, result);
        }
        if (status["closeBlocked"].toBool(true)) return;
        static const QStringList names{"Bridge Probe", "Bridge Research Probe"};
        if (step < names.size()) {
            if (step && !window->property("Bridge Probe").isValid()) return;
            auto action = window->findChild<QAction*>("actionTool");
            if (!action || !action->menu()) return;
            // MO2 builds the tool menu lazily. Ask its own slot to populate
            // the actions without focusing a window or sending user input.
            if (!populated) {
                populated = true;
                QMetaObject::invokeMethod(action->menu(), "aboutToShow", Qt::DirectConnection);
                return;
            }
            QList<QAction*> matches;
            for (auto* candidate : action->menu()->actions())
                if (candidate->text() == names[step] && candidate->isEnabled())
                    matches.append(candidate);
            if (matches.size() != 1) return;
            ++step;
            matches.front()->trigger(); // The actual MO2 menu invokes display() asynchronously.
            return;
        }
        if (step == names.size()) {
            if (!qEnvironmentVariableIsEmpty("MO2_BRIDGE_PROBE_SHA256")) {
                const auto jobs = window->property("Bridge Native Results");
                if (!jobs.isValid()) return;
                result.insert("research", jobs.toJsonObject());
            }
            for (const auto& name : names) {
                auto report = window->property(name.toUtf8().constData());
                if (!report.isValid()) return;
                result.insert(name, report.toJsonObject());
            }
            result.insert("installer", window->property("Bridge Installer Probe").toBool());
            result.insert("state", "ready");
            result.insert("downloads", status);
            if (save(path, result)) ++step;
        }
        QFile request(root + "/close.json");
        if (!request.open(QIODevice::ReadOnly) || request.size() > 1024) return;
        const auto command = QJsonDocument::fromJson(request.readAll()).object();
        if (command["pid"] != result["pid"] || command["boot"] != boot ||
            command["seq"] != status["seq"] || command["action"] != "close") return;
        // Only the private offline fixture may be closed, after the owning
        // runner has separately checked Queue, process identity and the report.
        monitor->refresh();
        const auto final = monitor->snapshot();
        if (final["closeBlocked"].toBool(true) || final["seq"] != command["seq"] ||
            !QDir(host.downloadsPath()).isEmpty() || !fixture(host, root) ||
            QApplication::activeModalWidget() || QApplication::activePopupWidget() ||
            !window->isEnabled()) return;
        timer.stop();
        result.insert("state", "closing");
        if (save(path, result)) window->close();
    }

public:
    Session(MOBase::IOrganizer& organizer, QMainWindow* main, const QString& dir)
        : QObject(main), host(organizer), window(main), root(dir),
          boot(QUuid::createUuid().toString(QUuid::Id128)) {
        const auto profiles = QDir::toNativeSeparators(root + "/profiles").toLower().toUtf8();
        const auto instance = QCryptographicHash::hash(profiles, QCryptographicHash::Sha256).toHex();
        monitor = new bridge::DownloadMonitor(host, window, QString::fromLatin1(instance), boot, this);
        result = {{"pid", QCoreApplication::applicationPid()}, {"boot", boot},
                  {"instance", QString::fromLatin1(instance)}, {"base", root},
                  {"version", host.appVersion().canonicalString()}, {"qt", qVersion()}};
        window->setProperty("Bridge Native Instance", QString::fromLatin1(instance));
        window->setProperty("Bridge Native Boot", boot);
        connect(&timer, &QTimer::timeout, this, [this] {
            try { poll(); }
            catch (...) { timer.stop(); qWarning("Bridge native fixture stopped"); }
        });
        timer.start(250);
    }
};
}

void live::exercise(MOBase::IOrganizer& host, QMainWindow* window) {
    const auto root = canonical(qEnvironmentVariable("MO2_BRIDGE_PROBE_ROOT"));
    if (window && fixture(host, root)) new Session(host, window, root);
}
