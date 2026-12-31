#pragma once
#include "text.h"
#include <QtEndian>
#include <bit>
#include <stdexcept>

namespace research::compat {
using Bytes = QByteArrayView;
[[noreturn]] inline void fail(const QString& reason) { throw std::runtime_error(reason.toStdString()); }

class Cursor {
    Bytes bytes;
    const char* message;
    qsizetype pos = 0;
    bool big;
public:
    explicit Cursor(Bytes view, const char* error, bool bigEndian = false)
        : bytes(view), message(error), big(bigEndian) {}
    qsizetype left() const { return bytes.size() - pos; }
    qsizetype offset() const { return pos; }
    Bytes tail() const { return bytes.sliced(pos); }
    Bytes take(qsizetype count) {
        if (count < 0 || count > left()) throw std::runtime_error(message);
        pos += count;
        return bytes.sliced(pos - count, count);
    }
    void skip(qsizetype count) { take(count); }
    template<class T> T get() {
        const auto raw = take(sizeof(T)).data();
        return big ? qFromBigEndian<T>(raw) : qFromLittleEndian<T>(raw);
    }
    quint8 byte() { return static_cast<quint8>(take(1).front()); }
    quint16 u16() { return get<quint16>(); }
    quint32 u32() { return get<quint32>(); }
    quint64 u64() { return get<quint64>(); }
    float f32() { return std::bit_cast<float>(u32()); }
    Bytes sized() { return take(u16()); }
};

inline QString text(Bytes raw) {
    while (!raw.isEmpty() && raw.back() == '\0') raw.chop(1);
    if (raw.contains('\0')) fail("embedded null in name");
    auto s = utf8(raw, false);
    if (!s) fail("invalid UTF-8 in name");
    return *s;
}

QByteArray unpackZlib(Bytes raw, qsizetype expected, const QString& subject, bool deflate = false);
QByteArray unpackBsa(Bytes compressed, quint32 version, qsizetype limit);
}
