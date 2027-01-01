// Differential test entry point only. Input is a single verified local file.
#include "archives.h"
#include "records.h"
#include "pex.h"
#include "crc32.h"
#include <QJsonDocument>
#include <QJsonArray>
#include <iostream>

using namespace research;
using namespace research::compat;
namespace {
QJsonObject summarize(const Plugin& plugin) {
    QCryptographicHash hash(QCryptographicHash::Sha256);
    auto bytes = [&](QByteArrayView data) {
        const auto n = qToLittleEndian<quint32>(quint32(data.size()));
        hash.addData(QByteArrayView(reinterpret_cast<const char*>(&n), 4));
        hash.addData(data);
    };
    auto name = [&](const QString& s) { bytes(s.toUtf8()); };
    auto number = [&](qint64 v) { bytes(QByteArray::number(v)); };
    auto ref = [&](const Form& id) { name(id.first); number(id.second); };
    auto own = plugin.own.keys();
    auto overrides = plugin.overrides.keys();
    std::sort(own.begin(), own.end());
    std::sort(overrides.begin(), overrides.end());
    for (auto id : std::as_const(own)) { number(id); number(plugin.own.value(id)); }
    for (const auto& id : std::as_const(overrides)) { ref(id); number(plugin.overrides.value(id)); }
    const auto ids = QString::fromLatin1(hash.result().toHex());
    hash.reset();
    qint64 scripts = 0, properties = 0;
    for (const auto& id : plugin.entries.keys) {
        const auto& entry = plugin.entries.at(id);
        ref(id); name(entry.kind); number(entry.deleted); number(entry.parsed); name(entry.editor);
        if (entry.npc) {
            for (const auto& target : entry.npc->refs) ref(target);
            number(entry.npc->traits ? int(*entry.npc->traits) : -1);
        }
        number(entry.models.size());
        for (const auto& [field, path] : entry.models) { name(field); name(path); }
        number(entry.links.size());
        for (const auto& target : entry.links) ref(target);
        number(entry.bindings.size());
        for (const auto& binding : entry.bindings) {
            ++scripts;
            name(binding.scope); name(binding.name); name(binding.function);
            number(binding.properties.size());
            for (const auto& property : binding.properties) {
                ++properties;
                name(property.name); number(property.kind);
                number(property.references.size() + property.values.size());
                for (const auto& [target, alias] : property.references) { ref(target); number(alias); }
                for (const auto& value : property.values) bytes(value);
            }
        }
    }
    QJsonArray bad;
    for (auto n : plugin.badIds) bad.append(qint64(n));
    return {{"version", plugin.version}, {"masters", QJsonArray::fromStringList(plugin.masters)},
            {"light", plugin.light}, {"bad", bad}, {"entries", plugin.entries.size()},
            {"gaps", plugin.gaps.size()}, {"partial", plugin.partial.size()}, {"scripts", scripts},
            {"properties", properties}, {"ids", ids}, {"data", QString::fromLatin1(hash.result().toHex())}};
}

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
    if (command == "pex") {
        QJsonObject out;
        try {
            const auto item = decodePex(view.bytes());
            QJsonObject props;
            for (auto i = item.properties.cbegin(); i != item.properties.cend(); ++i)
                props.insert(i.key(), i.value());
            auto methods = item.functions.values();
            auto calls = item.calls.values();
            std::sort(methods.begin(), methods.end());
            std::sort(calls.begin(), calls.end());
            QJsonArray refs;
            for (const auto& [cls, method] : std::as_const(calls)) refs.append(QJsonArray{cls, method});
            out = {{"name", item.name}, {"parent", item.parent}, {"version", item.version},
                   {"calls", refs}, {"properties", props}, {"functions", QJsonArray::fromStringList(methods)}};
        } catch (const std::exception& exc) { out.insert("error", QString::fromUtf8(exc.what())); }
        try { out.insert("layout", pexLayout(view.bytes(), request.value("name").toString())); }
        catch (const std::exception& exc) { out.insert("layoutError", QString::fromUtf8(exc.what())); }
        view.verify();
        return out;
    }
    if (command == "plugin") {
        const auto report = summarize(Plugin(view.bytes(), path.section('\\', -1), true));
        view.verify();
        return report;
    }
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
