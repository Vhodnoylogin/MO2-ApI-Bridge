#include "records.h"
#include <cmath>

namespace research::compat {
QStringList Entry::modelPaths() const {
    QStringList result;
    for (const auto& model : models) result.append(model.second);
    return result;
}

Form Plugin::resolve(quint32 raw) const {
    const auto i = raw >> 24;
    if (i > masters.size()) fail("unresolved file-local master index");
    return {i == masters.size() ? key : masters.at(i), raw & 0xffffffu};
}

namespace {
constexpr qsizetype maxRecord = 64 * 1024 * 1024;

template<class Fn>
void fields(Bytes data, Fn visit) {
    Cursor reader(data, "subrecord outside record");
    std::optional<quint32> extended;
    while (reader.left()) {
        if (reader.left() < 6) fail("truncated subrecord");
        const auto field = reader.u32();
        const auto count = reader.u16();
        if (field == tag("XXXX")) {
            if (count != 4 || reader.left() < 4 || extended) fail("invalid XXXX size");
            extended = reader.u32();
            continue;
        }
        visit(field, reader.take(extended.value_or(count)));
        extended.reset();
    }
    if (extended) fail("dangling XXXX size");
}

struct Record {
    quint32 kind, flags, id;
    Bytes bytes;
    QByteArray buffer;
    Bytes payload() {
        if (bytes.size() > maxRecord) fail("oversized record");
        if (!(flags & 0x40000)) return bytes;
        Cursor packed(bytes, "missing uncompressed length");
        const auto length = packed.u32();
        if (length > maxRecord) fail("oversized compressed record");
        buffer = unpackZlib(packed.tail(), length, "compressed record");
        return buffer;
    }
};

QString code(quint32 value) {
    char raw[4];
    qToLittleEndian(value, raw);
    return QString::fromLatin1(raw, 4);
}

void header(Plugin& plugin, Record& record) {
    bool version = false;
    fields(record.payload(), [&](quint32 field, Bytes raw) {
        if (field == tag("MAST")) {
            const auto master = folded(text(raw));
            if (master.isEmpty() || plugin.masters.contains(master) || master.contains('/') ||
                master.contains('\\') || master.contains(':')) fail("missing, invalid or repeated MAST name");
            plugin.masters << master;
            if (plugin.masters.size() > 254) fail("invalid plugin header");
        } else if (field == tag("HEDR")) {
            if (version || raw.size() != 12) fail("invalid HEDR");
            version = true;
            plugin.version = std::nearbyint(double(Cursor(raw, "invalid HEDR").f32()) * 10000.0) / 10000.0;
        }
    });
    if (!version || !(plugin.version > 0 && plugin.version < 100)) fail("invalid plugin header");
    plugin.light = (record.flags & 0x200) || plugin.key.endsWith(".esl");
}

bool modelField(quint32 kind, quint32 field) {
    switch (kind) {
        case tag("ARMA"): return field == tag("MOD2") || field == tag("MOD3") || field == tag("MOD4") || field == tag("MOD5");
        case tag("ARMO"): return field == tag("MOD2") || field == tag("MOD4");
        case tag("ANIO"): case tag("STAT"): case tag("MSTT"): case tag("WEAP"): case tag("MISC"):
        case tag("FURN"): case tag("DOOR"): case tag("ACTI"): case tag("CONT"): case tag("ALCH"):
        case tag("INGR"): case tag("AMMO"): case tag("KEYM"): return field == tag("MODL");
        default: return false;
    }
}

void readEntry(Plugin& plugin, const Record& record, Entry& entry, Bytes bytes) {
    const auto kind = record.kind;
    if (kind == tag("NPC_")) entry.npc.emplace();
    fields(bytes, [&](quint32 field, Bytes data) {
        if (field == tag("VMAD")) {
            const auto reason = parseVmad(data, plugin, entry);
            if (!reason.isEmpty()) plugin.partial[{entry.kind, reason}].append(record.id);
        } else if (field == tag("EDID") && (kind == tag("NPC_") || kind == tag("ARMA") ||
                   kind == tag("ARMO") || kind == tag("QUST"))) {
            while (data.size() && !data.back()) data.chop(1);
            entry.editor = QString::fromUtf8(data);
        } else if (modelField(kind, field)) {
            auto path = folded(text(data).trimmed().replace('\\', '/'));
            qsizetype start = 0;
            while (start < path.size() && path.at(start) == '/') ++start;
            if (start == path.size()) return;
            path.remove(0, start);
            if (kind != tag("ARMA") && !path.endsWith(".nif")) return;
            if (!path.startsWith("meshes/")) path.prepend("meshes/");
            entry.models.emplaceBack(code(field), std::move(path));
        } else if (entry.npc && data.size() == 4 &&
                   (field == tag("RNAM") || field == tag("VTCK") || field == tag("TPLT"))) {
            const auto raw = qFromLittleEndian<quint32>(data.data());
            const auto i = field == tag("RNAM") ? 0 : field == tag("VTCK") ? 1 : 2;
            entry.npc->refs[i] = raw ? plugin.resolve(raw) : Form{};
        } else if (entry.npc && field == tag("ACBS") && data.size() >= 20) {
            entry.npc->traits = bool(qFromLittleEndian<quint16>(data.data() + 18) & 1);
        } else if (kind == tag("ARMO") && field == tag("MODL") && data.size() == 4) {
            if (const auto raw = qFromLittleEndian<quint32>(data.data())) entry.links.append(plugin.resolve(raw));
        }
    });
}

void parseRecord(Plugin& plugin, Record& record, bool content) {
    const auto index = record.id >> 24, local = record.id & 0xffffffu;
    const bool own = index == plugin.masters.size();
    if (plugin.light && own && local > 0xfff) plugin.badIds.append(record.id);
    if (!content || !record.id) return;
    const auto kind = record.kind;
    const bool deleted = record.flags & 0x20;
    if (own) plugin.own.insert(local, deleted ? 0 : kind);
    else if (index < plugin.masters.size()) plugin.overrides.insert(plugin.resolve(record.id), deleted ? 0 : kind);
    bool sparse = false;
    switch (kind) {
        case tag("REFR"): case tag("ACHR"): case tag("CELL"): case tag("WRLD"): case tag("DIAL"):
        case tag("INFO"): sparse = true; break;
        case tag("ARMO"): case tag("ARMA"): case tag("ACTI"): case tag("QUST"): case tag("MGEF"):
        case tag("BOOK"): case tag("WEAP"): case tag("MISC"): case tag("CONT"): case tag("FURN"):
        case tag("SPEL"): case tag("AMMO"): case tag("ALCH"): case tag("INGR"): case tag("FLOR"):
        case tag("RACE"): case tag("NPC_"): case tag("KEYM"): case tag("DOOR"): case tag("PERK"):
        case tag("ENCH"): case tag("LIGH"): case tag("SLGM"): case tag("HAZD"): case tag("PROJ"):
        case tag("SCRL"): case tag("TACT"): case tag("PACK"): case tag("SCEN"): case tag("ANIO"):
        case tag("STAT"): case tag("MSTT"): break;
        default: return;
    }
    try {
        const auto raw = deleted ? Bytes{} : record.payload();
        if (own && sparse && !raw.contains("VMAD")) return;
        const auto id = plugin.resolve(record.id);
        if (plugin.entries.contains(id)) fail("duplicate record identity");
        Entry entry;
        entry.kind = code(kind);
        entry.deleted = deleted;
        if (!deleted) readEntry(plugin, record, entry, raw);
        plugin.entries[id] = std::move(entry);
    } catch (const std::runtime_error& e) {
        plugin.gaps[QString::fromUtf8(e.what())].append(record.id);
        if (index <= plugin.masters.size()) {
            Entry unknown;
            unknown.kind = code(kind);
            unknown.parsed = false;
            plugin.entries[plugin.resolve(record.id)] = std::move(unknown);
        }
    }
}
}

Plugin::Plugin(Bytes blob, const QString& filename, bool content) : name(filename), key(folded(name)) {
    if (blob.size() < 24 || !blob.startsWith("TES4")) fail("missing TES4 header");
    Cursor source(blob, "record exceeds group");
    QList<qsizetype> ends{blob.size()};
    bool first = true;
    while (!ends.isEmpty()) {
        const auto left = ends.last() - source.offset();
        if (!left) { ends.removeLast(); continue; }
        if (left < 24) fail("truncated record header");
        const auto kind = source.u32(), size = source.u32(), flags = source.u32(), id = source.u32();
        source.skip(8);
        if (kind == tag("GRUP")) {
            if (size < 24 || size > left) fail("record exceeds group");
            if (ends.size() > 24) fail("nested groups exceed limit");
            ends.append(source.offset() - 24 + size);
            continue;
        }
        if (size > left - 24) fail("record exceeds group");
        Record record{kind, flags, id, source.take(size), {}};
        if (first) {
            header(*this, record);
            first = false;
            if (!content && !light) return;
        } else parseRecord(*this, record, content);
    }
}
}
