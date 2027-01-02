#include "binary.h"
#include <QtZlib/zlib.h>
#include <cstring>

namespace research::compat {
QByteArray unpackZlib(Bytes raw, qsizetype expected, const QString& subject, bool deflate) {
    // qUncompress can grow the buffer past the advertised size. Use the host
    // QtCore's prefixed zlib API directly to enforce a strict output budget.
    if (raw.size() > UINT32_MAX || expected < 0 || expected > 64 * 1024 * 1024)
        fail("oversized " + subject);
    QByteArray output(expected + 1, Qt::Uninitialized);
    z_stream state{};
    state.next_in = reinterpret_cast<Bytef*>(const_cast<char*>(raw.data()));
    state.avail_in = static_cast<uInt>(raw.size());
    state.next_out = reinterpret_cast<Bytef*>(output.data());
    state.avail_out = static_cast<uInt>(output.size());
    if (inflateInit2(&state, deflate ? -MAX_WBITS : MAX_WBITS) != Z_OK)
        fail("could not open zlib stream");
    const auto status = inflate(&state, Z_FINISH);
    inflateEnd(&state);
    if (status != Z_STREAM_END && status != Z_BUF_ERROR) fail("invalid " + subject + " zlib data");
    if (status != Z_STREAM_END || state.avail_in || state.total_out != expected)
        fail(subject + " length mismatch");
    output.chop(1);
    return output;
}

namespace {
qsizetype length(Cursor& data, int size) {
    if (size < 15) return size;
    qsizetype value = size;
    while (data.left()) {
        const auto extra = data.byte();
        value += extra;
        if (extra != 255) return value;
    }
    fail("short LZ4 length");
}

void expand(Bytes bytes, QByteArray& output, qsizetype end, qsizetype floor) {
    Cursor data(bytes, "short LZ4 offset");
    while (data.left()) {
        const auto token = data.byte();
        const auto count = length(data, token >> 4);
        if (count > data.left() || count > end - output.size()) fail("invalid LZ4 literals");
        output.append(data.take(count));
        if (!data.left()) return;
        const auto back = data.u16();
        const auto n = length(data, token & 15) + 4;
        const auto at = output.size();
        if (!back || at - back < floor || n > end - at) fail("invalid LZ4 match");
        output.resize(at + n);
        char* dest = output.data() + at;
        // Each copy is non-overlapping, including repeated single bytes.
        qsizetype copied = 0;
        while (copied < n) {
            const auto step = qMin(n - copied, copied + back);
            std::memcpy(dest + copied, dest - back, step);
            copied += step;
        }
    }
}
}

QByteArray unpackBsa(Bytes compressed, quint32 version, qsizetype limit) {
    if (compressed.size() < 5) fail("missing BSA compressed size");
    Cursor frame(compressed, "short LZ4 frame");
    const qsizetype expected = frame.u32();
    if (expected > limit || expected > 64 * 1024 * 1024) fail("oversized BSA decompressed member");
    if (version == 104) return unpackZlib(frame.tail(), expected, "BSA member");
    if (version != 105 || frame.left() < 4 || frame.u32() != 0x184d2204u) fail("unsupported BSA compression");
    const auto flags = frame.byte(), bd = frame.byte();
    if ((flags & 0xc3) != 0x40 || (bd & 0x8f) || (bd >> 4) < 4 || (bd >> 4) > 7)
        fail("unsupported LZ4 frame");
    const qsizetype maximum = qsizetype(1) << (8 + 2 * (bd >> 4));
    if ((flags & 8) && frame.u64() != quint64(expected)) fail("wrong LZ4 content size");
    frame.skip(1);
    QByteArray output;
    output.reserve(expected);
    while (auto field = frame.u32()) {
        const qsizetype size = field & 0x7fffffff;
        if (!size || size > maximum) fail("oversized LZ4 block");
        const auto raw = frame.take(size);
        const auto start = output.size();
        if (field >> 31) {
            if (size > expected - start) fail("LZ4 block exceeds declared output");
            output.append(raw);
        } else expand(raw, output, qMin(expected, start + maximum), (flags & 32) ? start : 0);
        if (flags & 16) frame.skip(4);
    }
    if (flags & 4) frame.skip(4);
    if (frame.left()) fail("trailing LZ4 bytes");
    if (output.size() != expected) fail("incorrect BSA unpacked size");
    return output;
}
}
