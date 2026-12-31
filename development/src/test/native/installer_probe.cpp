#include "install_paths.h"
#include "fomod.h"
#include <QCoreApplication>
#include <QJsonDocument>
#include <iostream>

using namespace bridge;
int main(int argc, char** argv) {
    QCoreApplication app(argc, argv);
    if (argc != 2) return 1;
    const Catalog messages(QString::fromLocal8Bit(argv[1]));
    std::string line;
    while (std::getline(std::cin,line)) {
        const auto body = QJsonDocument::fromJson(QByteArray::fromStdString(line)).object();
        QJsonObject reply;
        try {
            if (body.contains("xml")) {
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
        std::cout << QJsonDocument(reply).toJson(QJsonDocument::Compact).constData() << '\n';
    }
}
