// Differential test entry point only. Input is a single verified local file.
#include "archives.h"
#include "crc32.h"
#include <QJsonDocument>
#include <QJsonArray>
#include <iostream>

using namespace research;
using namespace research::compat;
namespace {
QJsonObject analyze(const QJsonObject& request) {
    auto command = request.value("kind").toString();
    if (command == "zlib" || command == "deflate" || command == "member") {
        const auto data = QByteArray::fromHex(request.value("hex").toString().toLatin1());
        const auto result = command == "member" ? unpackBsa(data, request.value("version").toInt(), 64 << 20)
            : unpackZlib(data, request.value("size").toInt(), "compressed record", command == "deflate");
        return {{"size", result.size()}, {"sha256", sha256(result)}};
    }
    const auto path = request.value("path").toString();
    LocalMapping view(path, request.value("size").toInteger(), request.value("time").toInteger());
    if (command == "archive") {
        const Archive table(view.bytes());
        QCryptographicHash proof(QCryptographicHash::Sha256);
        QJsonArray samples;
        const auto step = qMax<qsizetype>(table.keys.size() / 8, 1);
        qsizetype pos = 0;
        for (const auto& key : table.keys) {
            const auto desc = table.members.value(key);
            proof.addData(key.toUtf8());
            proof.addData(QByteArrayView("\0", 1));
            for (auto field : {desc.offset, desc.size, desc.version, quint32(desc.compressed), quint32(desc.embedded)}) {
                proof.addData(QByteArray::number(field));
                proof.addData(QByteArrayView("\0", 1));
            }
            if (pos++ % step == 0 && desc.size <= 2 * 1024 * 1024) {
                const auto data = desc.read(view.bytes());
                samples.append(QJsonObject{{"key", key}, {"size", data.size()}, {"sha256", sha256(data)}});
            }
        }
        view.verify();
        return {{"count", table.keys.size()}, {"sha256", QString::fromLatin1(proof.result().toHex())}, {"samples", samples}};
    }
    fail("unknown test kind");
}
}
int main() {
    std::string line;
    while (std::getline(std::cin, line)) {
        QJsonObject row;
        try {
            row = analyze(QJsonDocument::fromJson(QByteArray::fromStdString(line)).object());
        } catch (const std::exception& exc) {
            row.insert("error", QString::fromUtf8(exc.what()));
        }
        std::cout << QJsonDocument(row).toJson(QJsonDocument::Compact).constData() << std::endl;
    }
}
