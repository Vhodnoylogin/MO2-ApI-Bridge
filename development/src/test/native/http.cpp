// Loopback contract fixture. The owner intentionally blocks the main thread.
#include "http_server.h"
#include <QCoreApplication>
#include <QtConcurrentRun>
#include <cstdio>

using namespace bridge;
using namespace bridge::http;

int main(int argc, char** argv) {
    QCoreApplication app(argc, argv);
    const auto args = app.arguments();
    if (args.size() != 3) return 2;
    Settings config;
    config.messages = Catalog(args.at(1), args.at(2));
    const auto defaults = Limits::from({{"headerTimeoutSec", 0}, {"bodyTimeoutSec", "nan"},
                                        {"maxHandlers", true}, {"maxBodyBytes", -1}});
    if (defaults.headerMs != 15000 || defaults.bodyMs != 30000 ||
        defaults.maxHandlers != 16 || defaults.maxBodyBytes != 8388608) return 3;
    config.limits = Limits::from({{"headerTimeoutSec", 0.3}, {"bodyTimeoutSec", 0.4},
                                  {"maxBodyBytes", "64"}, {"maxHandlers", 2}});
    // Test credentials, never loaded by the plugin.
    config.token = "fixture-full";
    config.researchToken = "fixture-read";
    config.get = {{"/read", Access::Research}, {"/slow", Access::Full}};
    config.post = {{"/echo", Access::Full}, {"/observe", Access::Research}, {"/slow", Access::Full}};
    config.dispatch = [](const Request& request) {
        if (request.path == "/slow") return QtConcurrent::run([] {
            QThread::msleep(575);
            return Reply{200, QJsonObject{{"ok", true}}};
        });
        return QtFuture::makeReadyValueFuture(Reply{200, QJsonObject{{"body", request.args}}});
    };
    Server service, other;
    auto invalid = config;
    invalid.researchToken = invalid.token;
    if (other.start(invalid)) return 4;
    const auto first = service.start(config);
    if (!first || other.start(config, first)) return 5;
    if (first < 65525) {
        const auto retry = other.start(config, first, 10);
        if (retry <= first || retry >= first + 10) return 6;
        other.stop();
    }
    std::printf("%d\n", first);
    std::fflush(stdout);
    std::getchar();
    service.stop();
    return service.port() ? 7 : 0;
}
