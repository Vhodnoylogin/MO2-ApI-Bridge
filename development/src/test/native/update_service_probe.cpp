#include "update_service.h"
#include "update_response.h"
#include <QCoreApplication>
#include <QDateTime>
#include <QFile>
#include <QJsonDocument>
#include <QTemporaryDir>
#include <QThread>
#include <iostream>

using namespace bridge::updates;
namespace {
#define check(condition) do { if (!(condition)) throw std::runtime_error("Test failed at " + std::to_string(__LINE__)); } while(0)

const Page se{"skyrimspecialedition",7}, legacy{"skyrim",7};
const QByteArray page = R"({"files":[
    {"file_name":"first.zip","file_id":11,"category_id":4,"name":"Main SE","uploaded_timestamp":1600000000},
    {"file_name":"second.7z","file_id":"12","category_id":"1","name":"Main SE","uploaded_timestamp":"1700000000"}
]})";

QJsonObject wait(QFuture<QJsonObject> result) {
    QDeadlineTimer timer(10000);
    while (!result.isFinished() && !timer.hasExpired()) {
        QCoreApplication::processEvents();
        QThread::msleep(1);
    }
    check(result.isFinished() && !result.isCanceled());
    return result.result();
}
QFuture<Reply> fake(int status, const QByteArray& content={}, QJsonObject quota={}) {
    return QtFuture::makeReadyValueFuture(Reply{status,quota,content});
}
void put(const QTemporaryDir& root, const QString& path, const QByteArray& value={}) {
    QFile file(root.filePath(path));
    check(file.open(QIODevice::WriteOnly|QIODevice::NewOnly));
    check(file.write(value) == value.size());
}
Snapshot snapshot(const QTemporaryDir& root, const QList<Page>& pages) {
    Snapshot item;
    item.root = root.path();
    item.managed = "skyrimse";
    item.aliases = {{"skyrimse",se.first},{"skyrimvr",se.first},{"skyrim",legacy.first}};
    for (const auto& entry : pages) {
        item.targets.append(Target{{{"mod",entry.first},{"nexusId",entry.second},{"installationFile","old-1600000000.zip"}},entry});
        if (!entry.first.isEmpty() && entry.second > 0) item.pages[entry].installations.append("old-1600000000.zip");
    }
    return item;
}
void parse() {
    for (const QByteArray value : {"","[]","null","{}","{\"files\":true}","{\"files\":[null]}",
              R"({"files":[{"file_id":1.0}]})",R"({"files":[{"file_id":true}]})",
              R"({"files":[{"file_id":1,"uploaded_timestamp":false}]})",
              R"({"files":[{"file_id":1,"file_name":4}]})",R"({"files":[{"file_id":1,"name":[]}]})",
              R"({"files":[{"file_id":"0"}]})",R"({"files":[{"file_id":23,"uploaded_timestamp":-100}]})"})
        check(!parseFiles(value));
    const auto valid = parseFiles(page);
    check(valid && valid->size() == 2 && valid->last().toObject().value("category")=="main");
    check(parseFiles(R"({"files":[]})").has_value());
}

void simulate() {
    QTemporaryDir root("update-fixture-XXXXXX");
    check(root.isValid());
    put(root,"first.zip"); put(root,"first.zip.meta","[General]\nmodID=7\nfileID=11\ngameName=SkyrimVR\n");
    put(root,"alias.zip"); put(root,"alias.zip.meta","fileID=11\nmodID=7\n");
    put(root,"other.7z"); put(root,"other.7z.meta","fileID=12\nmodID=7\ngameName=Skyrim\n");
    put(root,"absent.zip.meta","modID=7\nfileID=12\ngameName=SkyrimSE\n");
    auto input = snapshot(root,{se,se,legacy});
    auto indexed = input;
    indexed.index();
    check(!indexed.issues && indexed.pages[se].downloaded.names.size()==2);
    check(indexed.pages[legacy].downloaded.names.size()==1 && !indexed.pages[se].downloaded.ids.contains(12));
    QList<Page> requests;
    QJsonObject settings{{"delaySec",0},{"netFailsBeforeStop",2}};
    Service channel(settings,{},[&](const Page& requested,int timeout) {
        check(timeout==30000);
        requests.append(requested);
        return fake(200,page);
    });
    const auto result = wait(channel.run(input));
    check(requests==QList<Page>({se,legacy}) && result.value("checked")==3);
    const auto items = result.value("mods").toArray();
    check(items[0].toObject().value("verdict")=="UPDATE-AVAILABLE");
    check(items[0]==items[1] && items[2].toObject().value("verdict")=="DOWNLOADED-NOT-INSTALLED");
    auto same = input;
    same.pages[legacy].installations.append("other-1700000000.7z");
    check(wait(channel.run(same)).value("mods").toArray().last().toObject().value("verdict")=="UP-TO-DATE");
    check(requests.size()==4);
    auto incomplete = input;
    incomplete.root = root.filePath("missing");
    const auto uncertain = wait(channel.run(incomplete));
    check(!uncertain.value("downloadsReadComplete").toBool(true) && uncertain.value("downloadReadIssues")==1);
    check(uncertain.value("checked")==0 && requests.size()==4);
    check(uncertain.value("mods").toArray()[0].toObject().value("verdict")=="ERROR");
    auto local = snapshot(root,{{"",1},{"",-1}});
    auto offline = wait(channel.run(local));
    check(requests.size()==4 && offline.value("checked")==0);
    check(offline.value("mods").toArray()[1].toObject().value("verdict")=="NO-NEXUS-ID");

    for (int status : {401,403,429,0,500,200}) {
        int count = 0;
        Service refused(settings,{},[&](const Page&,int) {
            ++count;
            return fake(status,"{}",{{"retry-after","600"}});
        });
        auto batch = wait(refused.run(input));
        check(batch.value("checked")==0 && batch.value("count")==count && batch.value("unchecked")==3-count);
        check(count == (status==0 ? 2 : status==500 || status==200 ? 3 : 1));
        check(batch.value("stopped").toString().isEmpty()==(count==3));
        if (status==429) {
            check(batch.value("quota").toObject().value("retry-after")=="600");
            check(wait(refused.run(input)).value("unchecked")==3 && count==1);
        }
    }
    int calls = 0;
    Service limited(settings,{},[&](const Page&,int) {
        return fake(200,page,{{"daily-remaining",++calls==1 ? "51" : "500"}});
    });
    auto first = limited.run(input), second = limited.run(input);
    check(wait(first).value("count").toInt()+wait(second).value("count").toInt()==3);
    check(calls==2 && wait(limited.run(input)).value("unchecked")==3);

    auto tick = QDeadlineTimer::current();
    qint64 delta = 0;
    calls = 0;
    Service paced({{"delaySec",.075}}, {}, [&](const Page&,int) {
        if (calls++) delta = QDeadlineTimer::current()-tick;
        tick = QDeadlineTimer::current();
        return fake(200,page);
    });
    check(wait(paced.run(input)).value("count")==3 && calls==2 && delta>=70);
    // Cancellation on a live service completes the failed request and
    // allows the next caller to use the same queue.
    bool cancel = true;
    Service interrupted(settings,{},[&](const Page&,int) {
        if (!cancel) return fake(200,page);
        QPromise<Reply> lost;
        lost.start();
        auto future = lost.future();
        future.cancel();
        lost.finish();
        cancel = false;
        return future;
    });
    bool failed = false;
    try { wait(interrupted.run(input)); }
    catch (...) { failed = true; }
    check(failed && !cancel);
    check(wait(interrupted.run(input)).value("checked")==3);

    // An unfinished request belongs only to the old server. A late reply
    // cannot wake another sweep on the new service.
    QPromise<Reply> pending;
    pending.start();
    bool sent = false;
    auto closing = std::make_unique<Service>(settings,bridge::Catalog{},[&](const Page&,int) {
        sent = true;
        return pending.future();
    });
    auto abandoned = closing->run(input);
    QDeadlineTimer active(3000);
    while (!sent && !active.hasExpired()) QCoreApplication::processEvents();
    check(sent);
    closing.reset();
    check(abandoned.isFinished() && abandoned.isCanceled());
    pending.addResult(Reply{200,{},page});
    pending.finish();
    QDeadlineTimer expired(3000);
    while (!abandoned.isFinished() && !expired.hasExpired()) QCoreApplication::processEvents();
    check(abandoned.isFinished() && abandoned.isCanceled());
}
}

int main(int argc,char** argv) {
    QCoreApplication app(argc,argv);
    try {
        parse();
        simulate();
        std::cout << "Offline update requests, pages, aliases, pacing, quota, errors and shutdown OK\n";
        return 0;
    } catch (const std::exception& error) {
        std::cerr << error.what() << "\n";
        return 1;
    }
}
