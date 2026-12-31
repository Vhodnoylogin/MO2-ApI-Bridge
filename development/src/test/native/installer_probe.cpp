#include "install_paths.h"
#include <QCoreApplication>
#include <QJsonDocument>
#include <iostream>

using namespace bridge;
int main(int argc, char** argv) {
    QCoreApplication app(argc, argv);
    std::string line;
    while (std::getline(std::cin,line)) {
        const auto body = QJsonDocument::fromJson(QByteArray::fromStdString(line)).object();
        QJsonObject reply;
        try {
            if (body.contains("card")) reply = install::reversal(body.value("card").toObject(),body.value("keep").toBool());
            else reply.insert("files",install::mappings(body.value("files")));
        } catch (const install::SelectionError& e) {
            reply = {{"reason",e.reason},{"index",e.index < 0 ? QJsonValue(QJsonValue::Null) : QJsonValue(e.index)}};
        }
        std::cout << QJsonDocument(reply).toJson(QJsonDocument::Compact).constData() << '\n';
    }
}
