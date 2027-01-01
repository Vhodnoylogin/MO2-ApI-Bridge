// A self-contained adversarial child for the private pipe. All file access
// is limited to this test image. It never loads MO2 or opens a network socket.
#include "research_job.h"
#include <QCoreApplication>
#include <QCryptographicHash>
#include <QFile>
#include <QJsonDocument>
#include <QThread>
#include <array>
#include <cstdio>
#include <fcntl.h>
#include <io.h>
#include <iostream>

namespace {
int child() {
    _setmode(_fileno(stdout), _O_BINARY);
    std::string line;
    std::getline(std::cin, line);
    auto request = QJsonDocument::fromJson(QByteArray::fromStdString(line)).object();
    auto which = request.value("case").toString();
    auto endpoint = request.value("endpoint").toObject();
    auto send = [](const QJsonObject& msg) {
        const auto data = QJsonDocument(msg).toJson(QJsonDocument::Compact);
        std::cout.write(data.constData(), data.size());
        std::cout << std::endl;
    };
    if (which == "timeout" || which == "cancel") {
        QThread::sleep(8);
        return 4;
    }
    if (which == "empty") return 0;
    if (which.startsWith("compat-")) {
        const bool huge = which == "compat-size";
        const auto fragment = [&](const QString& name) {
            QJsonObject row{{"profile", name}, {"observed", QJsonObject{}}, {"counts", QJsonObject{}},
                            {"findings", QJsonArray{}}, {"generators", QJsonObject{}}};
            if (which == "compat-incomplete") row.remove("findings");
            if (huge) row.insert("content", QString(9 << 20, 'x'));
            send({{"profile", row}});
        };
        QJsonArray order;
        for (int i = 1; i <= (huge ? 8 : 2); ++i) {
            const auto name = QString::number(which == "compat-duplicate" ? 1 : i);
            if (which != "compat-empty") fragment(name);
            order.append(which == "compat-order" ? QString::number(3 - i) : name);
        }
        if (which == "compat-empty") order = {};
        if (which == "compat-missing") return 0;
        if (which == "compat-error") { send({{"error", "changed"}}); return 1; }
        send({{"result", QJsonObject{{"schema", "skyrim-autotest/compatibility/1"}, {"game", "Skyrim VR"},
             {"source", "saved"}, {"liveVerified", which == "compat-live"}, {"recommendations", QJsonObject{}},
             {"projectionIssues", QJsonArray{}}, {"readComplete", false}, {"profiles", order}}}});
        if (which == "compat-extra") fragment("3");
        return 0;
    }
    if (which == "malformed") {
        std::cout << "incomplete" << std::endl;
        return 0;
    }
    if (which == "oversize") {
        std::cout << std::string(16 * 1024 * 1024, 'x') << std::endl;
        return 0;
    }
    if (which == "wrong-key" || which == "wrong-port" || which == "mutation" || which == "read") {
        send({{"read", which == "mutation" ? "window" : "session"}, {"body", QJsonValue::Null},
              {"key", which == "wrong-key" ? QJsonValue("wrong") : endpoint.value("token")},
              {"port", which == "wrong-port" ? QJsonValue(0) : endpoint.value("port")}});
        std::getline(std::cin, line);
        if (QJsonDocument::fromJson(QByteArray::fromStdString(line)).object().value("ok") != true) return 3;
    }
    const QJsonObject result{{"result", QJsonObject{
        {"schema", which == "schema" ? "mo2-bridge/saved/1" : "mo2-bridge/observed/1"}, {"complete", true}}}};
    send(result);
    if (which == "two") send(result);
    if (which == "trailing") std::cout << "x" << std::flush;
    return which == "failed" ? 1 : 0;
}

bool check(const QString& which, const QString& exe, const QByteArray& digest) {
    bridge::ResearchJob task(nullptr);
    QEventLoop loop;
    int completions = 0, reads = 0;
    bool matched = false;
    QJsonObject body{{"mode", which.startsWith("compat-") ? "compatibility" : "observe"}};
    if (which == "compat-wrong-selection") body.insert("profile", "1");
    QJsonObject inputs{{"case", which}, {"request", body}};
    if (which == "compat-saved") {
        const QJsonArray saved{QJsonObject{{"profile", "2"}}};
        inputs.insert("previous", QJsonObject{{"profiles", saved}});
    }
    task.start(exe, which == "bad-image" ? QByteArray(64, 'a') : digest,
        inputs,
        [&](const QString&, const QJsonValue&) {
            ++reads;
            return QtFuture::makeReadyValueFuture(QJsonObject{{"ok", true}});
        }, [&](const QJsonObject& report, const QString& error) {
            ++completions;
            matched = which == "read" ? (report.value("complete") == true && error.isEmpty()) :
                (report.isEmpty() && !error.isEmpty());
            if (which == "compat-ok") {
                const auto rows = report.value("profiles").toArray();
                matched = error.isEmpty() && report.value("readComplete") == false && rows.size() == 2 &&
                    rows.first().toObject().value("profile") == "1" && rows.last().toObject().value("profile") == "2";
            }
            if (which == "compat-size") matched &= error.contains("64 MiB");
            if (which == "cancel") matched &= error == "cancelled";
            if (which == "timeout") matched &= error == "timedOut";
            loop.quit();
        }, which == "timeout" ? 100 : 4000);
    if (which == "cancel") QTimer::singleShot(100, &task, &bridge::ResearchJob::cancel);
    QTimer::singleShot(6000, &loop, &QEventLoop::quit);
    loop.exec();
    task.cancel();
    QCoreApplication::processEvents();
    return matched && completions == 1 && reads == (which == "read" ? 1 : 0);
}
}

int main(int argc, char** argv) {
    QCoreApplication app(argc, argv);
    if (argc == 1) return child();
    if (app.arguments().mid(1) != QStringList{"--test"}) return 2;
    const auto path = app.applicationFilePath();
    QFile image(path);
    QCryptographicHash hash(QCryptographicHash::Sha256);
    if (!image.open(QIODevice::ReadOnly) || !hash.addData(&image)) return 3;
    image.close();
    const auto digest = hash.result().toHex();
    constexpr auto tests = std::array{"read", "wrong-key", "wrong-port", "mutation", "bad-image", "schema",
        "two", "trailing", "empty", "malformed", "failed", "timeout", "cancel", "oversize",
        "compat-ok", "compat-saved", "compat-wrong-selection", "compat-error", "compat-empty", "compat-size",
        "compat-order", "compat-duplicate", "compat-incomplete", "compat-missing", "compat-live", "compat-extra"};
    for (const auto test : tests) {
        if (!check(test, path, digest)) {
            std::cerr << "Failed Research job case " << test << std::endl;
            return 1;
        }
    }
    std::cout << "Research child, reads, profile frames, failures, limits, cancellation "
              << tests.size() << "/" << tests.size() << std::endl;
    return 0;
}
