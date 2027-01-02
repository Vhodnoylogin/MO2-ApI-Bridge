#pragma once
#include <QByteArrayView>
#include <array>

namespace bridge {
// IEEE CRC-32 (ZIP, ParallaxGen and the Launch Queue frame). Pass a prior
// finalized value to continue a stream. SHA-256 remains the input pin.
inline quint32 crc32(QByteArrayView bytes, quint32 previous = 0) {
    static constexpr auto table = [] {
        std::array<quint32, 256> values{};
        for (quint32 i = 0; i < values.size(); ++i) {
            auto v = i;
            for (int bit = 0; bit < 8; ++bit)
                v = (v >> 1) ^ (0xedb88320u & (0u - (v & 1)));
            values[i] = v;
        }
        return values;
    }();
    auto value = ~previous;
    for (unsigned char byte : bytes)
        value = (value >> 8) ^ table[(value ^ byte) & 0xff];
    return ~value;
}
}
