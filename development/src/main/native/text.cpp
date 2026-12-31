#include "text.h"
#include <QCryptographicHash>
#include <QList>
#include <QStringDecoder>
#include <algorithm>

namespace research {
// Qt simple case folding does not expand names such as Straße to strasse.
QString folded(const QString& name) {
    struct Mapping { char32_t code; char32_t text[4]; };
    static constexpr Mapping mappings[] = {
#include "casefold.inc"
    };
    QString key;
    key.reserve(name.size());
    for (char32_t ch : name.toUcs4()) {
        if (ch < 128) {
            key.append(QChar(static_cast<char16_t>(ch >= 'A' && ch <= 'Z' ? ch + 32 : ch)));
            continue;
        }
        auto it = std::lower_bound(std::begin(mappings), std::end(mappings), ch,
            [](const Mapping& m, char32_t value) { return m.code < value; });
        if (it != std::end(mappings) && it->code == ch) key += QString::fromUcs4(it->text);
        else key += QString::fromUcs4(&ch, 1);
    }
    return key;
}

std::optional<QString> utf8(QByteArrayView raw, bool removeBom) {
    QStringConverter::Flags flags = QStringConverter::Flag::Stateless;
    if (!removeBom) flags |= QStringConverter::Flag::ConvertInitialBom;
    QStringDecoder decoder(QStringDecoder::Utf8, flags);
    QString value = decoder.decode(raw);
    if (decoder.hasError()) return std::nullopt;
    return value;
}

QString sha256(QByteArrayView bytes) {
    return QString::fromLatin1(QCryptographicHash::hash(bytes, QCryptographicHash::Sha256).toHex());
}
}
