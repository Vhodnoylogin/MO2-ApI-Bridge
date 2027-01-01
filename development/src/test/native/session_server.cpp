// Supply read-only profile roots via stdin, never through the HTTP request.
#include "session.h"
#include "host_config.h"
#include "text.h"
#include <QCoreApplication>
#include <QJsonDocument>
#include <QTimer>
#include <QtConcurrent/QtConcurrentRun>
#include <windows.h>
#include <iostream>

using namespace bridge;
int main(int argc, char** argv) {
    QCoreApplication app(argc, argv);
    const auto args = app.arguments();
    std::string line;
    if (args.size() != 3 || !std::getline(std::cin, line)) return 2;
    const auto input = QJsonDocument::fromJson(QByteArray::fromStdString(line)).object();
    const auto paths = input.value("paths").toObject();
    SessionOptions options;
    options.boot = identifier();
    options.profiles = paths.value("profiles").toString();
    options.instance = research::sha256(options.profiles.toLower().toUtf8());
    options.messages = Catalog(args.at(1));
    options.version = bridge::NativeVersion;
    options.build = research::sha256("test session");
    options.directory = args.at(2) + "/research";
    options.docs = args.at(2) + "/API.md";
    Events events;
    MutationGate mutations;
    Host host;
    host.fresh = {{"/test/async", http::Access::Research}};
    host.queries = {{"/procs", http::Access::Full}, {"/windows", http::Access::Full}};
    host.changes = {{"/profiles/select", "profileSelect"}};
    int accepted = 0;
    host.write = [&](const Change& change) {
        change.check();
        if (auto blocked = change.danger(); !blocked.isEmpty()) return QtFuture::makeReadyValueFuture(blocked);
        return QtFuture::makeReadyValueFuture(QJsonObject{{"accepted", ++accepted}});
    };
    host.read = [](const QString& path, const QJsonObject& request) {
        if (path == "/procs" || path == "/windows")
            return QtFuture::makeReadyValueFuture(QJsonObject{{"procs", QJsonArray{}}, {"running", 0}});
        return QtConcurrent::run([request]() -> QJsonObject {
            if (request.value("unexpected").toBool()) throw std::runtime_error("private");
            if (!request.contains("success")) throw std::invalid_argument("Invalid snapshot rows");
            return request;
        });
    };
    std::atomic<qint64> seq = 1;
    std::atomic_bool busy = false;
    std::atomic_int closes = 0;
    host.activity = [&] {
        return QJsonObject{{"state", busy ? "busy" : "idle"}, {"closeBlocked", busy.load()}, {"seq", seq.load()},
            {"birth", qint64(133996928035356123)}, {"updatedTickMs", qint64(GetTickCount64())},
            {"serverBootId", options.boot}, {"instanceId", options.instance}, {"pid", QCoreApplication::applicationPid()}};
    };
    host.refreshDownloads = [] {};
    host.canClose = [] { return true; };
    host.closeWindow = [&] { ++closes; };
    host.profile = [&] { return input.value("profile").toString(); };
    host.roots = [&](const QString&) { return paths; };
    host.ping = [&] {
        return QJsonObject{{"profile", host.profile()}, {"game", input.value("game")}, {"ok", true},
                           {"busyKnown", true}, {"busy", QJsonValue::Null}, {"closeCalls", closes.load()},
                           {"downloadActivity", host.activity()}};
    };
    for (int i = 0; i < 257; ++i) events.add("mods.state", {"test"});
    events.add("downloads.idle", {}, {{"state", "idle"}});
    http::Settings settings;
    settings.token = input.value("token").toString().toLatin1();
    settings.researchToken = input.value("read").toString().toLatin1();
    Session service(options, host, mutations, events, &app);
    const auto port = service.start(settings, 0);
    if (!port) return 3;
    std::cout << port << std::endl;
    auto* waiter = QThread::create([&] {
        std::string command;
        MutationGate::Hold held;
        while (std::getline(std::cin, command) && command != "quit") {
            if (command == "begin-run") held = mutations.acquire("run", options.boot);
            else if (command == "earlier-run") held = mutations.acquire("run", "earlier");
            else if (command == "other-mutation") held = mutations.acquire("install", options.boot);
            else if (command == "end-run") held.reset();
            else if (command == "change") events.add("profiles.changed");
            else {
                busy = command == "busy";
                ++seq;
            }
            std::cout << "changed" << std::endl;
        }
        QMetaObject::invokeMethod(&app, &QCoreApplication::quit);
    });
    waiter->start();
    app.exec();
    service.stop();
    waiter->wait();
    delete waiter;
}
