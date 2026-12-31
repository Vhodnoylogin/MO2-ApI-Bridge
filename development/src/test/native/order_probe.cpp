#include "order_evidence.h"
#include "plugin_markers.h"
#include "plugin_transitions.h"
#include <QJsonDocument>
#include <iostream>
#include <string>

namespace {
QStringList strings(const QJsonValue& value) {
    return value.toVariant().toStringList();
}
}

int main() {
    using namespace bridge::order;
    std::string line;
    while (std::getline(std::cin, line)) {
        const auto request = QJsonDocument::fromJson(QByteArray::fromStdString(line)).object();
        const auto names = strings(request.value("order"));
        QJsonObject out;
        if (request.contains("rows")) {
            const Dependencies graph(request.value("rows").toArray());
            const Projection plan(graph, request.value("body").toObject(), {}, request.value("disk"),
                                  "digest", "profile", "root");
            out = plan.result;
            out.insert("approved", plan.approved);
        } else if (request.contains("raw")) {
            const Markers sample(QByteArray::fromHex(request.value("raw").toString().toLatin1()));
            const auto result = sample.update(request.value("wanted").toObject());
            out = {{"raw", QString::fromLatin1(result.bytes.toHex())},
                   {"missing", QJsonArray::fromStringList(result.missing)}, {"unchanged", result.changed.isEmpty()},
                   {"changed", QJsonArray::fromStringList(result.changed)}, {"states", sample.activation(names)}};
        } else {
            try {
                out = check(names, request.value("states").toObject(), strings(request.value("masters")),
                            strings(request.value("disk")), strings(request.value("plugins")));
            } catch (const std::invalid_argument& e) { out = {{"verified", false}, {"error", e.what()}}; }
        }
        std::cout << QJsonDocument(out).toJson(QJsonDocument::Compact).constData() << '\n';
    }
}
