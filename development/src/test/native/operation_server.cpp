// Loopback-only fixture. No organizer, game, local files or real commands.
#include "json_wire.h"
#include "main_jobs.h"
#include <QCoreApplication>
#include <QTimer>
#include <cstdio>

using namespace bridge;
using namespace bridge::http;

namespace {
void require(bool truth) {
    if (!truth) throw std::runtime_error("Native operation invariant failed");
}

void independent(const Catalog& catalog) {
    MutationGate gate;
    require(gate.readable() == 0);
    auto hold = gate.acquire("run", "A", 0);
    require(hold && !gate.readable() && !gate.acquire("run", "B"));
    hold->waitingForProcess = true;
    require(gate.readable("A") == 1 && !gate.readable("B") && !gate.readable());
    auto retained = hold;
    hold.reset();
    require(gate.active(retained, "A") && !gate.active(retained, "B"));
    retained.reset();
    require(gate.readable() == 1 && !gate.acquire("toggle", "B", 0));
    auto change = gate.acquire("toggle", "B", 1);
    change->waitingForProcess = true;
    require(!gate.readable("B"));
    change.reset();
    Operations first("boot", catalog, 1, 100, 3);
    const Request input{"/apply", {{"operationId", "attempt"}, {"expectedServerBootId", "boot"}}, true};
    Record entry;
    Response completion;
    auto reply = first.invoke(input, [&](const Record& accepted) {
        entry = accepted;
        return completion.future();
    });
    const auto pending = first.retire();
    require(pending.size() == 1);
    Operations next("later", catalog, 2);
    next.retain(pending);
    require(next.draining() && next.status(entry->id).status == 200);
    completion.finish({200, QJsonObject{{"applied", true}}});
    require(reply.result().status == 200 && !next.draining());
    entry->deferClose(3, {{"pid", 12}, {"seq", 4}, {"state", "busy"}}, "test");
    const auto status = next.status(entry->id).payload.toObject();
    require(status.value("serverBootId") == "boot" && status.value("stages").toArray().size() == 3 &&
            status.value("mo2Close").toObject().value("operationId") == "attempt" &&
            status.value("result").toObject().value("applied").toBool());
    const auto conflict = next.invoke(input, {}).result();
    require(conflict.status == 400);
    const auto repeat = first.invoke(input, {}).result();
    require(repeat.status == 200 && repeat.payload.toObject().value("applied").toBool());
    require(first.invoke({"/apply", {}, true}, {}).result().status == 500);
    Operations capped("boot", catalog, 1);
    int calls = 0;
    auto fail = [&](const Record&) -> QFuture<Reply> { ++calls; throw std::invalid_argument("declined"); };
    require(capped.invoke(input, fail).result().status == 400);
    require(capped.invoke(input, fail).result().status == 400 && calls == 1);
    require(capped.invoke({"/apply", {}, true}, fail).result().status == 500 && calls == 1);
}

QString query(const Request& r, const char* key) {
    return r.args.value(key).toArray().at(0).toString();
}
}

int main(int argc, char** argv) {
    QCoreApplication app(argc, argv);
    const auto args = app.arguments();
    if (args.size() != 3) return 2;
    Settings config;
    config.messages = Catalog(args.at(1), args.at(2));
    const auto boot = QString("boot");
    independent(config.messages);
    MainJobs jobs(app, boot, config.messages, 64);
    Operations operations(boot, config.messages, 64, 130);
    MutationGate mutations;
    std::atomic_int calls = 0;
    config.token = "fixture-full";
    config.get = {{"/operations", Access::Full}, {"/state", Access::Full}, {"/read", Access::Full}};
    config.post = {{"/apply", Access::Full}, {"/hash", Access::Full}, {"/queue", Access::Full}};
    config.dispatch = [&](const Request& request) -> QFuture<Reply> {
        if (request.path == "/hash")
            return ready({200, QJsonObject{{"hash", fingerprint(request.args, request.rawBody)}}});
        if (request.path == "/operations") {
            const auto job = query(request, "jobId");
            return ready(job.isEmpty() ? operations.status(query(request, "id")) : jobs.status(job));
        }
        if (request.path == "/state")
            return ready({200, QJsonObject{{"calls", calls.load()}, {"mutation", mutations.current()},
                                           {"observation", mutations.observation()}}});
        if (request.path == "/read") {
            const auto delay = query(request, "delay").toInt();
            return jobs.submit([delay] {
                QThread::msleep(qBound(0, delay, 1000));
                return Reply{200, QJsonObject{{"ok", true}}};
            }, 80);
        }
        return operations.invoke(request, [&](const Record& record) {
            auto lease = mutations.acquire("fixture", boot);
            if (!lease) return ready({200, QJsonObject{{"applied", false}, {"why", "busy"}}});
            return jobs.submit([&, body = request.args] {
                require(QThread::currentThread() == app.thread());
                ++calls;
                QThread::msleep(qBound(0, body.value("delay").toInt(), 1000));
                return Reply{200, QJsonObject{{"applied", true}, {"body", body}}};
            }, request.path == "/queue" ? 70 : 3000, record, std::move(lease));
        });
    };
    Server service;
    auto port = service.start(config);
    require(port);
    std::printf("%d\n", port);
    std::fflush(stdout);
    auto* waiter = QThread::create([&] { std::getchar(); QMetaObject::invokeMethod(&app, &QCoreApplication::quit); });
    waiter->start();
    app.exec();
    service.stop();
    jobs.close();
    waiter->wait();
    delete waiter;
}
