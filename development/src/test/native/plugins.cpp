#include "saved_plugins.h"
#include <QJsonDocument>
#include <iostream>
#include <string>

int main() {
    std::string line;
    while (std::getline(std::cin, line)) {
        const auto input = QJsonDocument::fromJson(QByteArray::fromStdString(line));
        if (!input.isObject()) return 1;
        const auto result = research::savedPlugins(input["documents"].toObject(),
                                                    input["game"].toString());
        std::cout << QJsonDocument(result).toJson(QJsonDocument::Compact).constData()
                  << std::endl;
    }
}
