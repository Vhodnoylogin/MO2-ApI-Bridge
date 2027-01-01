#include "pex.h"
#include "reader_version.h"

namespace research::compat {
namespace {
// One stream reader with two contracts. Static discovery accepts 3.1 and
// 3.2. A bound loose script receives the stricter Skyrim declaration check.
class Pex final : public Cursor {
    QList<Bytes> table;
    Interface info;
    bool strict;

    QString symbol(quint32 index) const {
        if (index >= table.size()) fail("list index out of range");
        const auto raw = table.at(index);
        const auto invalid = std::find_if(raw.begin(), raw.end(), [](unsigned char c) { return c > 127; });
        if (invalid != raw.end())
            fail(QString("'ascii' codec can't decode byte 0x%1 in position %2: ordinal not in range(128)")
                 .arg(quint8(*invalid), 2, 16, QChar('0')).arg(invalid - raw.begin()));
        return QString::fromLatin1(raw).toLower();
    }
    QString symbol() { return symbol(u16()); }
    std::pair<quint8, quint32> value() {
        const auto kind = byte();
        switch (kind) {
        case 0: return {kind, 0};
        case 1: case 2: return {kind, u16()};
        case 3: case 4: return {kind, u32()};
        case 5: return {kind, byte()};
        default: fail("tuple index out of range");
        }
    }

    void function() {
        if (strict) { symbol(); skip(6); }
        else skip(8);
        const auto flags = byte();
        if (!strict && (flags & ~3)) fail("invalid PEX function flags");
        const auto params = u16();
        if (strict) {
            for (int i = 0; i < params; ++i) { symbol(); symbol(); }
        } else skip(4 * params);
        const auto locals = u16();
        skip(4 * locals);
        const auto count = u16();
        if (strict && ((flags & ~3) || ((flags & 2) && (count || locals))))
            fail("invalid PEX function declaration");
        for (int i = 0; i < count; ++i) {
            const auto opcode = byte();
            if (opcode >= operandCounts.size()) fail("tuple index out of range");
            if (opcode == 25 && !strict) {
                const auto target = value(), method = value();
                if (target.first == 1 && method.first == 1)
                    info.calls.insert({symbol(target.second), symbol(method.second)});
                value();
            } else {
                for (int j = 0; j < operandCounts[opcode]; ++j) value();
            }
            if (opcode >= 23 && opcode <= 25) {
                const auto [kind, n] = value();
                if (kind != 3 || n > 255) fail(strict ? "invalid PEX call length" : "invalid PEX call");
                for (quint32 j = 0; j < n; ++j) value();
            }
        }
    }

    void readHeader() {
        if (strict) {
            if (take(8) != Bytes("\xfa\x57\xc0\xde\x03\x02\x00\x01", 8)) fail("expected a Skyrim 3.2 PEX");
        } else {
            if (take(5) != Bytes("\xfa\x57\xc0\xde\x03", 5)) fail("unsupported PEX header");
            const auto minor = byte();
            if ((minor != 1 && minor != 2) || u16() != 1) fail("unsupported PEX dialect");
            info.version = "3." + QString::number(minor);
        }
        skip(8);
        for (int i = 0; i < 3; ++i) skip(u16());
        for (int i = u16(); i; --i) table.append(sized());
        const auto debug = byte();
        if (debug == 1) {
            skip(8);
            for (int i = u16(); i; --i) { skip(7); skip(2 * u16()); }
        } else if (debug) fail("invalid PEX debug header");
        skip(3 * u16());
        if (u16() != 1) fail(strict ? "wrong PEX class or count" : "expected one PEX object");
        info.name = symbol();
    }

    void readObject() {
        info.parent = symbol();
        skip(8);
        for (int i = u16(); i; --i) { skip(8); value(); }
        for (int i = u16(); i; --i) {
            const auto key = symbol();
            if (strict) skip(8);
            else {
                const auto type = symbol();
                if (info.properties.contains(key)) fail("duplicate PEX property");
                info.properties.insert(key, type);
                skip(6);
            }
            const auto flags = byte();
            if (!flags || flags == 4 || flags > 7) fail("invalid PEX property");
            if (flags & 4) symbol();
            else {
                if (flags & 1) function();
                if (flags & 2) function();
            }
        }
        for (int i = u16(); i; --i) {
            symbol();
            for (int j = u16(); j; --j) {
                info.functions.insert(symbol());
                function();
            }
        }
        if (left()) fail("trailing PEX data");
    }

public:
    bool alternate = false;
    Pex(Bytes data, const QString* expected)
        : Cursor(data, expected ? "truncated PEX" : "truncated PEX interface", true), strict(expected != nullptr) {
        readHeader();
        if (expected && info.name != folded(*expected)) fail("wrong PEX class or count");
        const auto size = take(4);
        if (qFromBigEndian<quint32>(size.data()) != left() + 4) {
            if (qFromLittleEndian<quint32>(size.data()) != left())
                fail(strict ? "wrong PEX object size" : "unqualified PEX object length");
            alternate = true;
        }
        readObject();
    }
    Interface finish() { return std::move(info); }
};
}
Interface decodePex(Bytes data) { return Pex(data, nullptr).finish(); }
QString pexLayout(Bytes data, const QString& expectedName) {
    return Pex(data, &expectedName).alternate ? "little_endian_payload_only" : "standard";
}
}
