#include "image_info.h"
#include "mod_observation.h"
#include "path_analysis.h"
#include "json_wire.h"
#include "provenance.h"
#include <QJsonDocument>
#include <iostream>
#include <string>

int main() {
    for (std::string line; std::getline(std::cin, line);) {
        const auto input = QJsonDocument::fromJson(QByteArray::fromStdString(line)).object();
        QJsonObject out;
        try {
            const auto mode = input.value("mode");
            if (mode == "pe")
                out = bridge::image::headers(QByteArray::fromHex(input.value("data").toString().toLatin1()),
                                             input.value("dll").toBool());
            else if (mode == "stored") {
                out = bridge::metadata::attach({}, input.value("raw").toString(), true, {}, 20);
            } else if (mode == "origin") {
                const auto origins = input.value("sources").toObject();
                out = bridge::inventory::pathReport("Pack", {"One", "Two", "One"},
                    {input.value("before").toObject(), origins},
                    bridge::inventory::PathSample{input.value("after").toObject(), origins}, input.value("members").toObject());
            } else if (mode == "digest")
                out = {{"digest", bridge::inventory::orderDigest(input.value("rows").toArray())}};
            else out = bridge::metadata::assess(input.value("record"), input.value("current").toObject(),
                {input.value("files"), input.value("error").toString()}, input.value("limit").toInt(),
                bridge::numberHints(QByteArray::fromStdString(line)).toObject().value("record").toObject());
        } catch (const std::invalid_argument& e) { out = {{"error", e.what()}}; }
        std::cout << QJsonDocument(out).toJson(QJsonDocument::Compact).constData() << '\n';
    }
}
