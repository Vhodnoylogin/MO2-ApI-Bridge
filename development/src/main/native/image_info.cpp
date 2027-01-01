#include "image_info.h"
#include <QJsonArray>
#include <QtEndian>
#include <stdexcept>

namespace bridge::image {
namespace {
struct Section { qint64 base, size, start; };
template<typename T>
T number(QByteArrayView data, qint64 offset) {
    if (offset < 0 || offset > data.size() - qint64(sizeof(T))) throw std::invalid_argument("Truncated PE");
    return qFromLittleEndian<T>(data.data() + offset);
}
}

QJsonObject headers(QByteArrayView data, bool dll) {
    const auto u16 = [data](qint64 at) { return number<quint16>(data, at); };
    const auto u32 = [data](qint64 at) -> qint64 { return number<quint32>(data, at); };
    const auto pe = u32(60);
    if (u16(0) != 0x5a4d || pe > data.size() - 4 || u32(pe) != 0x4550)
        throw std::invalid_argument("Invalid PE signature");
    const auto machine = u16(pe + 4), count = u16(pe + 6), size = u16(pe + 20), flags = u16(pe + 22);
    const auto optional = pe + 24;
    const auto magic = u16(optional);
    const int directory = magic == 0x10b ? 96 : magic == 0x20b ? 112 : 0;
    if (!directory || size < directory || count < 1 || count > 96 || bool(flags & 0x2000) != dll)
        throw std::invalid_argument(dll ? "Invalid DLL header" : "Invalid executable header");
    if (optional + size + count * 40 > data.size()) throw std::invalid_argument("Truncated section table");
    QList<Section> sections;
    for (int i = 0; i < count; ++i) {
        const auto at = optional + size + i * 40;
        sections.append({u32(at + 12), u32(at + 16), u32(at + 20)});
    }
    const auto offset = [&](qint64 address, qint64 len) {
        qint64 found = -1;
        for (const auto& section : std::as_const(sections)) {
            const auto delta = address - section.base;
            if (delta < 0 || delta + len > section.size) continue;
            if (found >= 0) throw std::invalid_argument("Invalid section reference");
            found = section.start + delta;
        }
        if (found < 0 || found + len > data.size()) throw std::invalid_argument("Invalid section reference");
        return found;
    };
    QJsonArray imports;
    if (u32(optional + directory - 4) >= 2) {
        if (size < directory + 16) throw std::invalid_argument("Missing import directory");
        const auto table = u32(optional + directory + 8);
        if (table) {
            const auto entries = qMin<qint64>(1024, u32(optional + directory + 12) / 20);
            bool terminated = false;
            for (int i = 0; i < entries; ++i) {
                const auto at = offset(table + 20 * i, 20);
                const auto address = u32(at + 12);
                if (!address && !u32(at) && !u32(at + 4) && !u32(at + 8) && !u32(at + 16)) {
                    terminated = true;
                    break;
                }
                const auto start = offset(address, 1);
                const auto part = data.sliced(start, qMin<qint64>(256, data.size() - start));
                const auto length = part.indexOf('\0');
                if (length <= 0) throw std::invalid_argument("Invalid import name");
                offset(address, length + 1);
                const auto name = part.first(length);
                for (unsigned char c : name) if (c >= 128) throw std::invalid_argument("Invalid import name");
                imports.append(QString::fromLatin1(name));
            }
            if (!terminated) throw std::invalid_argument("Unterminated or excessive imports");
        }
    }
    return {{"machine", machine}, {"architecture", machine == 0x8664 ? "x64" : machine == 0x14c ? "x86" :
        machine == 0xaa64 ? "ARM64" : "unknown"}, {"imports", imports}};
}
}
