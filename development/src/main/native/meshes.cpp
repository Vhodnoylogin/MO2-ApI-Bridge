#include "inspection.h"

namespace research::compat {
namespace {
struct Texture {
    quint32 block;
    qsizetype slot;
    QString name;
};
struct Textures {
    QList<Texture> refs;
    QList<QJsonObject> issues;
};

Bytes string(Cursor& reader) {
    const auto n = reader.u32();
    if (n > (1 << 20)) fail("oversized NIF string");
    return reader.take(n);
}

QString textureName(Bytes raw) {
    if (auto s = utf8(raw, false)) return s->trimmed();
    static constexpr char16_t windows1252[] = u"€�‚ƒ„…†‡ˆ‰Š‹Œ�Ž��‘’“”•–—˜™š›œ�žŸ";
    static_assert(std::size(windows1252) == 33);
    QString s;
    s.reserve(raw.size());
    for (unsigned char c : raw)
        s.append(QChar(c >= 128 && c < 160 ? windows1252[c - 128] : char16_t(c)));
    return s.trimmed();
}

void textureSet(Textures& output, quint32 block, Bytes payload) {
    QList<Bytes> entries;
    try {
        Cursor reader(payload, "truncated NIF header or block");
        const auto count = reader.u32();
        if (count > 64) fail("unexpected texture count " + QString::number(count));
        for (quint32 i = 0; i < count; ++i) {
            auto raw = string(reader);
            while (raw.size() && !raw.back()) raw.chop(1);
            entries.append(raw);
        }
        if (reader.left()) fail("inconsistent texture set size");
    } catch (const std::runtime_error& e) {
        output.issues.append({{"block", qint64(block)}, {"size", payload.size()}, {"slot", QJsonValue::Null},
                              {"reason", QString::fromUtf8(e.what())}});
        return;
    }
    for (qsizetype i = 0; i < entries.size(); ++i) {
        const auto raw = entries.at(i);
        if (raw.size() < 4 || raw.last(4).compare(".dds", Qt::CaseInsensitive)) continue;
        const auto name = textureName(raw);
        try {
            if (name.startsWith('/') || name.startsWith('\\') || name.contains(QChar(0))) fail("invalid NIF texture name");
            auto path = normalized(name);
            if (!path.startsWith("textures/")) path.prepend("textures/");
            output.refs.append({block, i, std::move(path)});
        } catch (const std::runtime_error& e) {
            output.issues.append({{"block", qint64(block)}, {"slot", i}, {"reason", QString::fromUtf8(e.what())},
                                  {"value", name.left(512)}});
        }
    }
}

Textures textureSets(Bytes data) {
    Cursor reader(data, "truncated NIF header or block");
    const Bytes signature("Gamebryo File Format, Version 20.2.0.7\n");
    if (reader.take(signature.size()) != signature || reader.u32() != 0x14020007 ||
        reader.byte() != 1 || reader.u32() != 12) fail("unsupported NIF header");
    const auto count = reader.u32(), version = reader.u32();
    if (count > 200000 || (version != 83 && version != 100)) fail("unsupported NIF stream");
    for (int i = 0; i < 3; ++i) reader.skip(reader.byte());
    QList<Bytes> names;
    for (auto i = reader.u16(); i; --i) names.append(string(reader));
    Cursor kinds(reader.take(count * 2), "invalid NIF types"), sizes(reader.take(count * 4), "invalid NIF sizes");
    const auto n = reader.u32();
    reader.skip(4);
    if (n > 500000) fail("oversized NIF string table");
    for (quint32 i = 0; i < n; ++i) string(reader);
    reader.skip(qsizetype(reader.u32()) * 4);
    Textures result;
    for (quint32 block = 0; block < count; ++block) {
        const auto kind = kinds.u16();
        const auto length = sizes.u32();
        if (kind >= names.size() || length > reader.left()) {
            auto reason = QString("invalid NIF block range at block %1, offset %2, size %3")
                .arg(block).arg(reader.offset()).arg(length);
            for (const auto& item : std::as_const(result.issues)) {
                if (!item.value("slot").isNull()) continue;
                reason += QString(". First suspect texture block %1, size %2, %3")
                    .arg(item.value("block").toInteger()).arg(item.value("size").toInteger()).arg(item.value("reason").toString());
                break;
            }
            fail(reason);
        }
        const auto payload = reader.take(length);
        if (names.at(kind) == "BSShaderTextureSet") textureSet(result, block, payload);
    }
    return result;
}
using Origin = std::pair<QString, QString>;
struct Absent {
    QMap<QString, QJsonObject> paths;
    qsizetype references = 0;
};
}

QJsonObject meshes(Assets& assets, const Content& content) {
    QJsonObject result;
    QHash<Origin, QJsonObject> counts;
    Ordered<Origin, Absent> missing;
    auto paths = assets.meshes;
    std::sort(paths.begin(), paths.end());
    for (const auto& name : std::as_const(paths)) {
        const auto origin = assets.modSource(name);
        const auto& [source, archive] = origin;
        if (source.isNull()) { increment(result, "baseArchiveOnly"); continue; }
        auto& stats = counts[origin];
        increment(stats, "candidates");
        const auto ref = content.modelRefs.constFind(name);
        const bool linked = ref != content.modelRefs.cend();
        if (linked) increment(stats, "linked");
        const auto decoded = assets.extract(name, "textureSets", textureSets, 64 << 20);
        if (!decoded) { increment(result, "unparsed"); continue; }
        const auto record = linked ? QJsonValue(ref.value()) : QJsonValue();
        increment(result, decoded->issues.isEmpty() ? "parsed" : "partial");
        for (auto issue : decoded->issues) {
            const auto rule = issue.value("slot").isNull() ? "invalid_texture_block" : "invalid_texture_slot";
            increment(result, rule);
            issue.insert("mesh", name);
            issue.insert("archive", nullable(archive));
            issue.insert("record", record);
            assets.findings.add("review", rule, source, issue);
        }
        increment(result, "slots", decoded->refs.size());
        for (const auto& [block, slot, texture] : decoded->refs) {
            if (assets.contains(texture)) continue;
            auto& group = missing[origin];
            ++group.references;
            auto& previous = group.paths[texture];
            if (previous.isEmpty() || (linked && previous.value("record").isNull()))
                previous = {{"mesh", name}, {"block", qint64(block)}, {"slot", slot}, {"record", record}};
        }
    }
    for (const auto& origin : std::as_const(missing.keys)) {
        const auto& group = missing.at(origin);
        QJsonObject folders, origins;
        QJsonArray linked, inventory, examples;
        for (auto i = group.paths.cbegin(); i != group.paths.cend(); ++i) {
            (i->value("record").isObject() ? linked : inventory).append(i.key());
            increment(folders, i.key().section('/', 0, -2));
            origins.insert(i.key(), i.value());
            if (examples.size() < 12) {
                auto row = i.value();
                row.insert("texture", i.key());
                examples.append(row);
            }
        }
        assets.findings.add("review", "missing_texture", origin.first, {{"archive", nullable(origin.second)},
            {"count", group.paths.size()}, {"providerMeshes", counts.value(origin)}, {"referencedPaths", linked},
            {"inventoryOnly", inventory}, {"folders", folders}, {"references", group.references},
            {"paths", strings(group.paths.keys())}, {"examples", examples}, {"origins", origins}});
    }
    return result;
}
}
