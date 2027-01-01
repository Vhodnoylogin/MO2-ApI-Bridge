#include "order_evidence.h"
#include "profile_selection.h"
#include "text.h"
#include "plugin_markers.h"
#include "plugin_transitions.h"
#include <QJsonDocument>
#include <iostream>
#include <string>

namespace {
QStringList strings(const QJsonValue& value) {
    return value.toVariant().toStringList();
}

QJsonObject selection(const QJsonObject& request) {
    using namespace bridge::environment;
    QMap<QString,QByteArray> inputs;
    QJsonObject hashes;
    const auto source = request["documents"].toObject();
    for (const auto& name : source.keys()) {
        inputs[name] = QByteArray::fromHex(source[name].toString().toLatin1());
        hashes.insert(name, research::sha256(inputs[name]));
    }
    const auto primary = strings(request["primary"]);
    auto plan = Reduction::apply(inputs, Selection::parse(request["policy"]), hashes, primary);
    Activation sample{strings(request["mods"]), strings(request["plugins"]), {}};
    for (const auto& name : strings(request["installed"])) sample.registeredPlugins.insert(name);
    plan.confirm(sample, primary);
    const auto rewrites = request["rewrites"].toObject();
    for (const auto& name : rewrites.keys())
        plan.checkRewrite(name, QByteArray::fromHex(rewrites[name].toString().toLatin1()));
    if (request.contains("recheck")) sample.plugins = strings(request["recheck"]);
    plan.confirm(sample, primary);
    QJsonObject receipt;
    plan.describe(receipt);
    return receipt;
}
}

int main() {
    using namespace bridge::order;
    std::string line;
    while (std::getline(std::cin, line)) {
        const auto request = QJsonDocument::fromJson(QByteArray::fromStdString(line)).object();
        const auto names = strings(request.value("order"));
        QJsonObject out;
        if (request.contains("documents")) {
            try { out = selection(request); }
            catch (const std::invalid_argument&) { out = {{"refused", true}}; }
        } else if (request.contains("rows")) {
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
