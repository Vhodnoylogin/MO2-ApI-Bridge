#include "saved_plugins.h"
#include "saved_document.h"
#include <QJsonDocument>
#include <iostream>
#include <string>

int main() {
    std::string line;
    while (std::getline(std::cin, line)) {
        const auto input = QJsonDocument::fromJson(QByteArray::fromStdString(line));
        if (!input.isObject()) return 1;
        if (input["name"].isString()) {
            std::optional<QByteArray> bytes;
            if (input["raw"].isString()) bytes = QByteArray::fromBase64(input["raw"].toString().toLatin1());
            auto doc = research::savedDocument(input["name"].toString(), bytes);
            std::cout << QJsonDocument(doc).toJson(QJsonDocument::Compact).constData() << std::endl;
            continue;
        }
        const auto result = research::savedPlugins(input["documents"].toObject(),
                                                    input["game"].toString());
        std::cout << QJsonDocument(result).toJson(QJsonDocument::Compact).constData()
                  << std::endl;
    }
}
