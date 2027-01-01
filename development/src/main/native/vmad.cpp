#include "records.h"

namespace research::compat {
namespace {
class Vmad : public Cursor {
    const Plugin& plugin;

    QString name() {
        const auto raw = sized();
        if (raw.contains('\0')) fail("embedded null in VMAD name");
        const auto value = utf8(raw, false);
        if (!value) fail("invalid UTF-8 in VMAD name");
        return folded(*value);
    }
    Object object(quint16 format) {
        const auto raw = take(8);
        const auto alias = qFromLittleEndian<qint16>(raw.data() + (format == 2 ? 2 : 4));
        const auto id = qFromLittleEndian<quint32>(raw.data() + (format == 2 ? 4 : 0));
        if (!id || id == UINT32_MAX) return {Form{}, alias};
        return {(id >> 24) > plugin.masters.size() ? Form{{}, id} : plugin.resolve(id), alias};
    }
    Property property(quint16 format) {
        Property value;
        value.name = name();
        value.kind = byte();
        skip(1);
        if (!value.kind) return value;
        if (value.kind > 15 || (value.kind > 5 && value.kind <= 10)) fail("unsupported VMAD property type");
        const auto count = value.kind > 10 ? u32() : 1u;
        const auto type = value.kind % 10;
        constexpr int widths[] = {0, 8, 2, 4, 4, 1};
        if (count > 1000000 || count > left() / widths[type]) fail("invalid VMAD property count");
        if (type == 1) {
            for (quint32 i = 0; i < count; ++i) value.references.append(object(format));
        } else if (type == 2) {
            for (quint32 i = 0; i < count; ++i) value.values.append(sized().toByteArray());
        } else value.values.append(take(count * widths[type]).toByteArray());
        return value;
    }
public:
    Vmad(Bytes data, const Plugin& owner) : Cursor(data, "truncated VMAD"), plugin(owner) {}

    quint16 scripts(const QString& scope, QList<Binding>& out) {
        const auto version = u16(), format = u16(), count = u16();
        if ((version != 4 && version != 5) || (format != 1 && format != 2))
            fail("unsupported VMAD version or object format");
        for (int i = 0; i < count; ++i) {
            Binding binding{scope, name(), {}, {}};
            skip(1);
            for (int j = u16(); j; --j) binding.properties.append(property(format));
            if (!binding.name.isEmpty()) out.append(std::move(binding));
        }
        return format;
    }

    QList<Binding> fragments(const QString& kind, quint16 format) {
        QList<Binding> extra;
        auto fragment = [&](int prefix) {
            skip(prefix);
            Binding binding{"fragment", name(), {}, name()};
            if (!binding.name.isEmpty()) extra.append(std::move(binding));
        };
        skip(1);
        if (kind == "QUST") {
            const auto count = u16();
            name();
            for (int i = 0; i < count; ++i) fragment(9);
            for (int i = u16(); i; --i) {
                const auto alias = object(format).second;
                scripts("alias:" + QString::number(alias), extra);
            }
        } else if (kind == "INFO" || kind == "PACK" || kind == "SCEN") {
            const auto flags = byte();
            if (flags & ~(kind == "PACK" ? 7 : 3)) fail("unknown VMAD fragment flags");
            name();
            for (int i = std::popcount(flags); i; --i) fragment(1);
            if (kind == "SCEN")
                for (int i = u16(); i; --i) fragment(6);
        } else if (kind == "PERK") {
            name();
            for (int i = u16(); i; --i) fragment(5);
        }
        if (left()) fail("unparsed VMAD extension");
        return extra;
    }
};
}

QString parseVmad(Bytes bytes, const Plugin& plugin, Entry& entry) {
    Vmad data(bytes, plugin);
    entry.bindings.clear();
    entry.attachments.clear();
    const auto format = data.scripts("direct", entry.bindings);
    for (const auto& binding : std::as_const(entry.bindings)) entry.attachments.insert(binding.name);
    if (data.left()) {
        // Preserve proven direct declarations even for an unknown fragment tail.
        try { entry.bindings.append(data.fragments(entry.kind, format)); }
        catch (const std::runtime_error& e) { return QString::fromUtf8(e.what()); }
    }
    return {};
}
}
