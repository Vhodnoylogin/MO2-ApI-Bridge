// Runs only from the Research menu action in the private ABI test fixture.
// The session and event boundary are supplied by this driver. The snapshot,
// profile state, physical files, VFS mappings and worker responses are real.
#include "live.h"
#include "organizer_read.h"
#include "research_job.h"
#include "text.h"
#include <iplugingame.h>
#include <QApplication>
#include <QDir>
#include <QElapsedTimer>
#include <QFileInfo>
#include <QJsonArray>
#include <QUrlQuery>
#include <QWidget>

namespace {
QString windows(const QString& path) {
    return QDir::toNativeSeparators(QDir::cleanPath(path));
}

class Analysis final : public QObject {
    MOBase::IOrganizer& host;
    QWidget* window;
    QString base, profile, instance, boot;
    bridge::OrganizerRead reader;
    QJsonObject results, roots;
    QJsonArray reads;
    qsizetype step = 0;
    QTimer heartbeat;
    QElapsedTimer interval;
    qint64 longest = 0;
    int ticks = 0;
    const QStringList jobs{"saved", "project", "downloads", "observe", "verify", "generators", "compatibility"};

    bool valid() const {
        return !instance.isEmpty() && !boot.isEmpty() && profile == "Bridge Native" &&
            QFileInfo(base).fileName().startsWith("native-test-") &&
            host.profileName() == profile && QFileInfo(host.basePath()).canonicalFilePath() == base &&
            QFileInfo(host.profilePath()).canonicalFilePath() == base + "/profiles/" + profile &&
            QFileInfo(host.modsPath()).canonicalFilePath() == base + "/mods" &&
            QFileInfo(host.downloadsPath()).canonicalFilePath() == base + "/downloads" &&
            QFileInfo(host.overwritePath()).canonicalFilePath() == base + "/overwrite" &&
            window->isEnabled() && !QApplication::activeModalWidget();
    }
    QJsonArray fixturePaths() const {
        return {"BridgeNative/тест.txt", "BridgeNative/removed.txt",
                "BridgeNative/absent.txt", "BridgeNative/override.txt"};
    }
    QJsonObject request(const QString& job) const {
        QJsonObject body{{"mode", job == "verify" ? QString("observe") : job}, {"profile", profile}};
        const auto paths = fixturePaths();
        if (job == "project") {
            QJsonArray selected;
            for (const auto& path : paths) selected.append("Data/" + path.toString());
            body.insert("paths", selected);
            body.insert("view", "vfs");
        } else if (job == "observe") body.insert("paths", paths);
        else if (job == "verify") {
            QJsonArray pins;
            for (qsizetype i = 0; i < paths.size(); ++i) {
                QJsonObject pin{{"path", paths.at(i)}};
                if (i == 0 || i == 3) {
                    const bool mod = i == 0;
                    pin.insert("real", windows(base + (mod ? "/mods/Higher/" : "/overwrite/") + paths.at(i).toString()));
                    pin.insert("sha256", research::sha256(mod ? QByteArray("Higher") : QByteArray("overwrite")));
                } else pin.insert("absent", true);
                pins.append(pin);
            }
            body.insert("pins", pins);
        }
        return body;
    }
    QFuture<QJsonObject> read(const QString& route, const QJsonValue& body) {
        if (!valid()) throw std::runtime_error("Fixture changed during a read");
        QJsonObject response;
        if (route == "session") {
            response = {{"serverBootId", boot}, {"instanceId", instance}, {"profilesPath", roots.value("profiles")},
                        {"capabilities", QJsonObject{{"vfsBatchVerification", true}, {"vfsBatchPathLimit", 256}}}};
        } else if (route == "events") {
            response = {{"serverBootId", boot}, {"cursor", 0}, {"profileCursor", 0},
                        {"mutation", QJsonObject{{"generation", 0}, {"active", false}}}};
        } else if (route == "ping") {
            response = {{"ok", true}, {"profile", host.profileName()}, {"game", host.managedGame()->gameShortName()},
                        {"busyKnown", true}, {"busy", QJsonValue::Null},
                        {"modsPath", host.modsPath()}, {"overwrite", host.overwritePath()}};
        } else if (route.startsWith("snapshot?")) {
            const QUrlQuery query(QString(route.mid(9)).replace('+', ' '));
            if (query.queryItemValue("expectedProfile", QUrl::FullyDecoded) != profile ||
                query.queryItemValue("expectedInstance", QUrl::FullyDecoded) != instance ||
                query.queryItemValue("expectedServerBootId", QUrl::FullyDecoded) != boot)
                throw std::runtime_error("Invalid snapshot scope");
            response = reader.snapshot();
        } else if (route == "vfs/lookup") response = reader.lookup(body.toObject());
        else if (route == "vfs/verify") {
            // Force a split. The two loose files are 6 and 9 bytes long.
            return reader.verify(body.toObject(), 10, 5000).then(this, [this, route, body](const QJsonObject& result) {
                reads.append(QJsonObject{{"route", route}, {"body", body}, {"answer", result}});
                return result;
            });
        } else throw std::runtime_error("Unexpected fixture route");
        reads.append(QJsonObject{{"route", route}, {"body", body}, {"answer", response}});
        return QtFuture::makeReadyValueFuture(response);
    }

    void finish(const QString& error = {}) {
        heartbeat.stop();
        if (!error.isEmpty()) results.insert("error", error);
        results.insert("reads", reads);
        results.insert("ticks", ticks);
        results.insert("maxTickGapMs", qMax(longest, interval.elapsed()));
        window->setProperty("Bridge Native Results", results);
        deleteLater();
    }

    void next() {
        if (!valid()) return finish("Invalid Research fixture");
        if (step == jobs.size()) return finish();
        const auto name = jobs.at(step++);
        const auto body = request(name);
        const auto prior = results.value("saved");
        QJsonObject message{{"instance", roots.value("instance")}, {"roots", roots}, {"request", body}};
        if (!prior.isUndefined()) message.insert("previous", prior);
        auto* job = new bridge::ResearchJob(this);
        job->start(base + "/research_worker.exe", qgetenv("MO2_BRIDGE_PROBE_SHA256"), message,
            [this](const QString& route, const QJsonValue& body) { return read(route, body); },
            [this, name, job](const QJsonObject& report, const QString& reason) {
                job->deleteLater();
                if (!reason.isEmpty()) return finish(name + " " + reason);
                results.insert(name, report);
                try { next(); }
                catch (...) { finish("Research fixture failed to continue"); }
            }, 45000);
    }

public:
    Analysis(MOBase::IOrganizer& organizer, QWidget* main)
        : QObject(main), host(organizer), window(main),
          base(QFileInfo(qEnvironmentVariable("MO2_BRIDGE_PROBE_ROOT")).canonicalFilePath()),
          profile(host.profileName()), instance(main->property("Bridge Native Instance").toString()),
          boot(main->property("Bridge Native Boot").toString()),
          reader(host, instance, boot, [] { return QJsonObject{{"generation", 0}, {"active", false}}; }, this) {
        roots = {{"instance", windows(QCoreApplication::applicationDirPath())},
                 {"game", windows(host.managedGame()->gameDirectory().absolutePath())},
                 {"profiles", windows(QFileInfo(host.profilePath()).absolutePath())},
                 {"mods", windows(host.modsPath())}, {"downloads", windows(host.downloadsPath())},
                 {"overwrite", windows(host.overwritePath())}};
        connect(&heartbeat, &QTimer::timeout, this, [this] {
            ++ticks;
            longest = qMax(longest, interval.restart());
        });
        interval.start();
        heartbeat.start(10);
        next();
    }
};
}

void live::research(MOBase::IOrganizer& host, QWidget* window) {
    if (window && live::requested()) new Analysis(host, window);
}
