#include "install_paths.h"
#include "archive_scan.h"
#include "fomod.h"
#include <QCoreApplication>
#include <QJsonDocument>
#include <iostream>
#include <Windows.h>

using namespace bridge;
int main(int argc, char** argv) {
    // All preflight operations must succeed with no child process available.
    // The job applies only to this disposable fixture, never to the host plugin.
    const auto job = CreateJobObjectW(nullptr,nullptr);
    JOBOBJECT_BASIC_LIMIT_INFORMATION limits{};
    limits.LimitFlags = JOB_OBJECT_LIMIT_ACTIVE_PROCESS;
    limits.ActiveProcessLimit = 1;
    if (!job || !SetInformationJobObject(job,JobObjectBasicLimitInformation,&limits,sizeof limits) ||
        !AssignProcessToJobObject(job,GetCurrentProcess())) return 2;
    QCoreApplication app(argc, argv);
    if (argc != 2) return 1;
    const Catalog messages(QString::fromLocal8Bit(argv[1]));
    install::ArchiveCache cache({},messages);
    std::string line;
    while (std::getline(std::cin,line)) {
        const auto body = QJsonDocument::fromJson(QByteArray::fromStdString(line)).object();
        QJsonObject reply;
        try {
            if (body.contains("archive")) {
                const auto files = body.contains("files") ? install::mappings(body.value("files")) : QJsonArray{};
                const auto archive = cache.inspect(body,body.value("discover").toBool(),files);
                if (files.isEmpty()) reply = fomod::evaluate(archive.configs,archive.members,body.value("states").toObject(),
                                                           body.value("route").toString(),body,"Fixture",messages);
                else reply = archive.evidence;
                reply.insert("archive",archive.path);
                reply.insert("archiveSha256",archive.digest);
                reply.insert("extracted",archive.extracted);
                archive.verify();
            } else if (body.contains("xml")) {
                fomod::Members members;
                for (const auto& path : body.value("members").toArray()) members.insert(path.toString().toLower(),path.toString());
                const auto bytes = QByteArray::fromBase64(body.value("xml").toString().toLatin1());
                const auto document = fomod::parse("Wrapper/FoMoD/ModuleConfig.xml",bytes);
                reply = fomod::evaluate({document}, members, body.value("states").toObject(),body.value("route").toString(),
                                        body,"Fixture",messages);
            } else if (body.contains("card")) reply = install::reversal(body.value("card").toObject(),body.value("keep").toBool());
            else reply.insert("files",install::mappings(body.value("files")));
        } catch (const install::SelectionError& e) {
            reply = {{"reason",e.reason},{"index",e.index < 0 ? QJsonValue(QJsonValue::Null) : QJsonValue(e.index)}};
        } catch (const std::invalid_argument&) { reply = {{"rejected",true}}; }
        catch (const std::exception& e) { reply = {{"failed",QString::fromUtf8(e.what())}}; }
        std::cout << QJsonDocument(reply).toJson(QJsonDocument::Compact).constData() << std::endl;
    }
}
