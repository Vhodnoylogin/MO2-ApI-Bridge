#include "plugin_graph.h"
#include <QJsonDocument>
#include <iostream>
#include <string>

int main() {
    std::string line;
    while (std::getline(std::cin, line)) {
        const auto args = QJsonDocument::fromJson(QByteArray::fromStdString(line)).object();
        QJsonObject out;
        try {
            const auto rows = args.value("plugins").toArray();
            const auto query = args.value("query").toObject();
            const auto mode = args.value("mode");
            if (mode == "diff") out = bridge::changes(args);
            else out = bridge::graph("Profile", rows, query, args.value("providers").toArray(), mode == "issues");
        } catch (const std::invalid_argument& e) { out = {{"error", e.what()}}; }
        std::cout << QJsonDocument(out).toJson(QJsonDocument::Compact).constData() << '\n';
    }
}
