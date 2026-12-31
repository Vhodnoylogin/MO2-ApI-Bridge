// Private pipe executable. The host selects the instance and verifies the session.
// Never accept paths from a public query or start a process here.
#include "saved_profiles.h"
#include <QJsonDocument>
#include <Windows.h>
#include <array>
#include <stdexcept>

namespace {
constexpr qsizetype maxFrame = 16 * 1024 * 1024;

QJsonObject receive() {
    QByteArray bytes;
    std::array<char, 16384> chunk;
    DWORD n;
    while (bytes.size() < maxFrame &&
           ReadFile(GetStdHandle(STD_INPUT_HANDLE), chunk.data(),
                    static_cast<DWORD>(chunk.size()), &n, nullptr) && n) {
        const QByteArrayView part(chunk.data(), n);
        const auto end = part.indexOf('\n');
        if (end < 0) {
            bytes.append(part);
            continue;
        }
        if (bytes.size() + end >= maxFrame || end + 1 != n) break;
        bytes.append(part.first(end));
        const auto doc = QJsonDocument::fromJson(bytes);
        if (!doc.isObject()) throw std::runtime_error("Invalid Bridge message");
        return doc.object();
    }
    throw std::runtime_error("Missing or oversized Bridge message");
}

bool send(QJsonObject message) {
    auto line = QJsonDocument(message).toJson(QJsonDocument::Compact);
    if (line.size() >= maxFrame)
        throw std::runtime_error("Research report exceeds 16 MiB. Select one profile or fewer paths.");
    line += '\n';
    for (qsizetype offset = 0; offset < line.size();) {
        DWORD n;
        if (!WriteFile(GetStdHandle(STD_OUTPUT_HANDLE), line.constData() + offset,
                       static_cast<DWORD>(line.size() - offset), &n, nullptr) || !n) return false;
        offset += n;
    }
    return true;
}

QJsonObject analyze(const QJsonObject& inputs) {
    const auto request = inputs.value("request").toObject();
    const auto roots = inputs.value("roots").toObject();
    const auto instance = inputs.value("instance").toString();
    const auto profile = request.value("profile");
    if (request.value("mode") != "saved") throw std::runtime_error("Unknown research mode");
    if (instance.isEmpty() || roots.value("instance").toString() != instance ||
        !roots.value("profiles").isString() || !roots.value("mods").isString() ||
        !roots.value("overwrite").isString() ||
        (!profile.isUndefined() && (!profile.isString() || profile.toString().isEmpty())) ||
        (!inputs.value("previous").isUndefined() && !inputs.value("previous").isNull()))
        throw std::runtime_error("Invalid saved request");
    return research::exportSaved(instance, roots, profile.toString());
}
}

int main() {
    try {
        return send({{"result", analyze(receive())}}) ? 0 : 1;
    } catch (const std::exception& error) {
        send({{"error", QString::fromUtf8(error.what()).left(512)}});
        return 1;
    }
}
