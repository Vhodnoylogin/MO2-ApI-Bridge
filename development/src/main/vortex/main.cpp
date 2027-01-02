#include "deployment.h"
#include "viewer.h"
#include <QFile>
#include <QJsonDocument>
#include <cstdio>
#include <fcntl.h>
#include <io.h>

namespace {
constexpr auto limit = 128 * 1024 * 1024;

QJsonObject parse(const QByteArray& bytes) {
    if (bytes.size() > limit) throw std::runtime_error("Input exceeds 128 MiB");
    const auto doc = QJsonDocument::fromJson(bytes);
    if (!doc.isObject()) throw std::runtime_error("Expected a single JSON object");
    return doc.object();
}

QJsonObject read(QFile& input) {
    const auto bytes = input.read(limit+1);
    if (input.error() != QFileDevice::NoError) throw std::runtime_error("Unreadable report");
    return parse(bytes);
}

QJsonObject inventory() {
    QByteArray bytes;
    char block[65536];
    while (bytes.size() <= limit) {
        const auto length = std::fread(block,1,sizeof(block),stdin);
        if (std::ferror(stdin)) throw std::runtime_error("Cannot read inventory");
        bytes.append(block,qsizetype(length));
        if (std::feof(stdin)) break;
    }
    return parse(bytes);
}

QJsonObject query(const QJsonObject& report, const QString& path) {
    vortex::check(report.value("schema") == "vortex-bridge/report/1", "Expected a saved Vortex Bridge report");
    auto key = research::folded(vortex::relative(path));
    if (!key.startsWith("data/") && !key.startsWith("root/")) key.prepend("data/");
    QJsonValue found(QJsonValue::Null);
    for (const auto& row : vortex::array(report,"files")) {
        if (research::folded(row.toObject().value("path").toString()) != key) continue;
        vortex::check(found.isNull(), "Ambiguous path");
        found = row;
    }
    return {{"schema","vortex-bridge/file/1"},{"source","saved-report"},
            {"instance",report.value("instance")},{"game",report.value("game")},{"profile",report.value("profile")},
            {"capturedAt",report.value("capturedAt")},{"deploymentComplete",report.value("deploymentComplete")},
            {"managerRechecked",report.value("managerRechecked")},{"pending",report.value("pending")},
            {"found",!found.isNull()},{"file",found}};
}
}

int wmain(int argc, wchar_t** argv) {
    if (_fileno(stdin)>=0) _setmode(_fileno(stdin), _O_BINARY);
    if (_fileno(stdout)>=0) _setmode(_fileno(stdout), _O_BINARY);
    try {
        const auto mode = argc > 1 ? QString::fromWCharArray(argv[1]) : QString{};
        QFile input;
        QJsonObject result;
        if (argc==1 || (argc==3 && mode=="--view")) {
            return vortex::openReport(argc==1 ? QString() : QString::fromWCharArray(argv[2]),read);
        }
        if (argc == 2 && mode == "--inspect") {
            result = vortex::inspect(inventory());
        } else if (argc == 4 && mode == "--file") {
            input.setFileName(QString::fromWCharArray(argv[2]));
            if (!input.open(QIODevice::ReadOnly)) throw std::runtime_error("Cannot open report");
            result = query(read(input), QString::fromWCharArray(argv[3]));
        } else {
            std::puts("Vortex Bridge 3.1.0\n  --view report.json\n  --inspect < inventory.json > report.json\n  --file report.json Data/relative/path");
            return mode == "--help" ? 0 : 2;
        }
        const auto bytes = QJsonDocument(result).toJson(QJsonDocument::Compact);
        if (bytes.size() > limit) throw std::runtime_error("Report exceeds 128 MiB");
        if (std::fwrite(bytes.constData(),1,bytes.size(),stdout) != size_t(bytes.size()) || std::fflush(stdout)) return 1;
        return 0;
    } catch (const std::exception& e) {
        std::fprintf(stderr,"%s\n",e.what());
        return 1;
    }
}
