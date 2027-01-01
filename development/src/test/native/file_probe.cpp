#include "guarded_file.h"
#include "environment_return.h"
#include "environment_stage.h"
#include <QJsonDocument>
#include <QCryptographicHash>
#include "text.h"
#include <QCoreApplication>
#include <QTemporaryDir>
#include <QFile>
#include <QDir>
#include <iostream>

namespace {
using namespace bridge;
void check(bool result) { if (!result) throw std::logic_error("Guard test failed"); }
template<class F> bool denied(F&& work) {
    try { work(); }
    catch (const std::exception&) { return true; }
    return false;
}
void write(const QString& name, const QByteArray& payload) {
    QFile f(name);
    check(f.open(QIODevice::WriteOnly | QIODevice::NewOnly) && f.write(payload) == payload.size());
}
void devBenchTest(const QString& root) {
    using namespace environment;
    Layout host;
    host.game = join(root, "game");
    host.mods = join(root, "mods");
    host.overwrite = join(root, "overwrite");
    host.plugins = join(root, "plugins");
    host.profiles = join(root, "profiles");
    for (const auto& path : {host.game, host.mods, host.plugins, host.profiles,
                             join(host.overwrite, "SKSE/Plugins/devbench")}) check(QDir().mkpath(path));
    const auto source = join(root, "prepared.json");
    const auto path = join(host.overwrite, DevBenchConfig);
    const QByteArray input = R"({"port":1000,"alwaysActive":true,"extra":{"key":true}})";
    write(source, input);
    write(path, input);
    const auto original = files::stamp(path);
    const auto hash = research::sha256(input);
    const QJsonObject entry{{"kind","stagedPlugin"}, {"resourceId","test"}, {"destination",DevBenchConfig},
                            {"source",source}, {"sha256",hash}, {"beforeSha256",hash}};
    const QJsonObject config{{"schema",ResourceSchema}, {"entries",QJsonArray{entry}}};
    write(join(root, "environment-resources.json"), QJsonDocument(config).toJson());
    StagedPlugins stage(host, Registry::load(root), QJsonArray{entry}, 1024);
    stage.prepare();
    stage.publish();
    stage.audit();
    stage.returnDevBench(0, 0); // no write requires no assumption of game activity
    const auto rewrite = [&](const QByteArray& bytes) {
        QFile file(path);
        check(file.open(QIODevice::WriteOnly | QIODevice::ExistingOnly | QIODevice::Truncate));
        check(file.write(bytes) == bytes.size());
        file.close();
        return files::stamp(path).modified;
    };
    const auto reject = [&](const QByteArray& bytes) {
        const auto t = rewrite(bytes);
        check(denied([&] { stage.returnDevBench(t - 1, t + 1); }));
        check(readFile(path) == bytes && denied([&] { stage.audit(); }));
    };
    const auto output = QByteArray("{\r\n") + input.mid(1, input.size()-2) +
        R"(,"disableVanityCamera":true,"allowMemoryWrites":false,"autoDismissMenus":[],"allowedOrigins":[]})";
    reject(QByteArray(output).replace("1000", "1001"));
    reject(QByteArray(output).replace("false", "true"));
    reject(QByteArray(output).replace("[]", "null"));
    reject(QByteArray(output).replace("\"key\":true", "\"key\":1"));
    reject(QByteArray(output).replace("\"extra\"", "\"unknown\""));
    reject(QByteArray(output).replace("\"extra\"", "\"port\":1000,\"extra\""));
    reject(QByteArray(output).replace("\"port\":1000,", ""));
    for (const auto& bytes : {output, input + "\r\n"}) {
        const auto t = rewrite(bytes);
        check(denied([&] { stage.returnDevBench(0, 0); }));
        check(denied([&] { stage.returnDevBench(t - 3, t - 1); }));
        check(denied([&] { stage.returnDevBench(t + 1, t + 3); }));
        check(readFile(path) == bytes);
        stage.returnDevBench(t - 1, t + 1);
        check(readFile(path) == input);
        check(stage.receipt(false).first().toObject().value("devBenchRewriteSha256") == research::sha256(bytes));
        stage.audit();
    }
    const auto saved = join(root, "saved");
    check(QFile::rename(path, saved));
    write(path, output);
    const auto t = files::stamp(path).modified;
    check(denied([&] { stage.returnDevBench(t - 1, t + 1); }));
    check(readFile(path) == output && denied([&] { stage.discard(); }));
    check(QFile::remove(path) && QFile::rename(saved, path));
    stage.discard();
    check(files::stamp(path) == original && readFile(path) == input);
    std::cout << "DevBench repeated write-back, strict defaults, provenance and recovery OK\n";
}
void returnTest(const QString& root) {
    using namespace environment;
    Layout host;
    host.profile = "fixture";
    host.game = join(root, "game");
    host.plugins = join(root, "plugins");
    host.profiles = join(root, "profiles");
    const Lease lease{"test", host.profile, "vr-hardware"};
    Proof proof;
    proof.cache = join(host.plugins, "data/RootBuilder/Game/1");
    const auto data = join(host.plugins, "data/RootBuilder");
    for (const auto& path : {join(host.profiles, host.profile), join(proof.cache, "Backup"), join(root, "inputs"),
                             join(host.game, "unused")}) check(QDir().mkpath(path));
    const auto old = join(host.game, "stock.txt");
    const auto backup = join(proof.cache, "Backup/stock.txt");
    write(old, "original");
    write(backup, "original");
    const auto bindings = integrations(host, lease);
    proof.evidence = {{"rootDNA", bindings.dna}, {"fileWatchdog", bindings.watchdog},
                      {"rootBuilder", QJsonObject{{"data", scan(data, Kind::Plain).evidence()}}}};
    proof.original = scan(host.game, Kind::Game);
    check(QDir().mkpath(join(host.game, "nested/sub")));
    check(QFile::remove(old));
    QJsonObject rows;
    for (const auto& name : QStringList{"stock.txt", "nested/sub/a.txt", "b.txt"}) {
        const auto path = join(host.game, name);
        const auto source = join(root, "inputs/" + name.section('/', -1));
        const auto payload = name.toUtf8();
        write(source, payload);
        write(path, payload);
        auto info = pin(source);
        info.insert("source", source);
        proof.winners.insert(name, info);
        const auto hash = QCryptographicHash::hash(payload, QCryptographicHash::Md5).toHex();
        rows.insert(name, QJsonObject{{"Relative", name}, {"Source", source}, {"Hash", QString::fromLatin1(hash)}});
    }
    const auto journal = join(proof.cache, "BuildData.json");
    QJsonObject manifest{{"Copy", rows}, {"Link", QJsonObject{}}, {"USVFS", QJsonObject{}}};
    for (const auto& mode : {"Link", "USVFS"}) {
        manifest.insert(mode, QJsonObject{{"unexpected", 1}});
        write(journal, QJsonDocument(manifest).toJson());
        check(denied([&] { captureDeployment(host, proof); }));
        check(QFile::remove(journal));
        manifest.insert(mode, QJsonObject{});
    }
    write(journal, QJsonDocument(manifest).toJson());
    const auto receipt = captureDeployment(host, proof);
    const auto before = scan(host.game, Kind::Game);
    auto refuses = [&](Deployment changed) {
        check(denied([&] { ReturnPlan(host, lease, proof, changed).commit(); }));
        check(scan(host.game, Kind::Game) == before && readFile(journal) == QJsonDocument(manifest).toJson());
    };
    auto stale = receipt;
    stale.identity.id.file++;
    refuses(stale);
    stale = receipt;
    stale.copies["stock.txt"].stamp.id.file++;
    refuses(stale);
    stale = receipt;
    stale.copies["b.txt"].hash = QString(32, 'a');
    refuses(stale);
    stale = receipt;
    stale.created.begin().value().file++;
    refuses(stale);
    const auto extra = join(host.game, "other");
    write(extra, "not owned");
    check(denied([&] { ReturnPlan(host, lease, proof, receipt).commit(); }));
    check(readFile(extra) == "not owned" && QFile::remove(extra));
    check(QFile::remove(backup));
    write(backup, "different");
    refuses(receipt);
    check(QFile::remove(backup));
    write(backup, "original");
    ReturnPlan(host, lease, proof, receipt).commit();
    check(scan(host.game, Kind::Game) == proof.original && readFile(old) == "original" && !QFile::exists(journal));
    std::cout << "Manifest, identity, backup, conflict, original and nested directory return passed\n";
}
void directoryLock(const QString& root) {
    const auto child = research::childPath(root, "directory");
    const auto grandchild = research::childPath(child, "held");
    check(QDir().mkpath(grandchild));
    const auto expected = research::LocalFolder(grandchild).id();
    {
        const research::LocalFolder hold(grandchild);
        if (!denied([&] { files::discardEmpty(grandchild, expected); }))
            throw std::logic_error("Identity-only directory handle allowed a delete");
        check(!QDir(root).rename("directory", "moved"));
        check(hold.id() == expected && research::LocalFolder(grandchild).id() == expected);
    }
    files::discardEmpty(grandchild, expected);
    check(QDir(root).rmdir("directory"));
}
void archiveTest(const QString& folder) {
    const auto root = environment::join(folder, "results/" + QString(112,'a') + "/" + QString(92,'b'));
    const auto contents = environment::join(folder, "FileWatchdog - Test - Проект");
    check(QDir().mkpath(root) && QDir().mkdir(contents));
    const auto dest = research::childPath(root, "FileWatchdog - Test - Проект");
    const auto id = research::LocalFolder(contents).id();
    write(research::childPath(contents, "probe.txt"), "verified");
    auto stale = id;
    ++stale.file;
    check(dest.size() > 260 && denied([&] { files::moveDirectory(contents, stale, dest); }));
    check(QDir().mkdir(dest) && denied([&] { files::moveDirectory(contents, id, dest); }));
    check(QDir().rmdir(dest));
    files::moveDirectory(contents, id, dest);
    check(research::LocalFolder(dest).id() == id &&
          research::readRequired(research::childPath(dest, "probe.txt")) == "verified");
    std::cout << "Directory identity, collision and long Unicode result destination OK\n";
}
void test(const QString& folder) {
    const auto path = research::childPath(folder, QString::fromUtf8("Проверка.txt"));
    const QByteArray input("one"), output("longer\0two", 10);
    QFile file(path);
    check(file.open(QIODevice::WriteOnly | QIODevice::NewOnly) && file.write(input) == input.size());
    file.close();
    const auto before = files::stamp(path);
    check(denied([&] { files::Guard wrong(path, before, research::sha256(output)); }));
    files::Guard guard(path, before, research::sha256(input));
    check(!file.open(QIODevice::WriteOnly | QIODevice::Append));
    check(denied([&] { files::Guard duplicate(path, before, research::sha256(input)); }));
    guard.replace(output);
    check(research::readRequired(path) == output);
    check(denied([&] { files::Guard stale(path, before, research::sha256(output)); }));
    files::Guard final(path, files::stamp(path), research::sha256(output));
    final.discard();
    check(research::children(folder).isEmpty());
}
}
int main(int argc, char** argv) {
    QCoreApplication app(argc, argv);
    try {
        QTemporaryDir temp(QCoreApplication::applicationDirPath() + "/guard-XXXXXX");
        check(temp.isValid());
        directoryLock(research::localPath(temp.path()));
        test(research::localPath(temp.path()));
        archiveTest(research::localPath(temp.path()));
        returnTest(research::localPath(temp.path()));
        devBenchTest(environment::join(research::localPath(temp.path()), "devbench"));
        std::cout << "Conditional file replacement, busy, stale, digest and cleanup passed\n";
    } catch (const std::exception& error) {
        std::cerr << error.what() << '\n';
        return 1;
    }
}
