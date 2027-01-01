#pragma once
#include <QRegularExpression>
#include <QXmlStreamReader>
#include <algorithm>

namespace research {
// Qt without the optional codecs rejects the "ascii" declaration in some
// Havok exports. UTF-8 is byte-identical only for a verified 7-bit document.
inline QByteArray xmlInput(QByteArray bytes) {
    if (!bytes.startsWith("<?xml")) return bytes;
    const auto end = bytes.indexOf("?>");
    if (end < 0) return bytes;
    static const QRegularExpression ascii(
        R"(^<\?xml\s+[^?]*\sencoding\s*=\s*['"]((?:us-)?ascii)['"])",
        QRegularExpression::CaseInsensitiveOption);
    const auto match = ascii.match(QString::fromLatin1(bytes.constData(), end));
    if (match.hasMatch() && std::all_of(bytes.cbegin(), bytes.cend(), [](uchar c) { return c < 128; }))
        bytes.replace(match.capturedStart(1), match.capturedLength(1), "UTF-8");
    return bytes;
}
// Reject DTDs before handing input to Qt, including UTF-16 declarations.
// Never supply a resolver for external resources.
inline bool xmlDeclarations(QByteArray bytes) {
    bytes.replace("\0", 1, "", 0);
    const auto upper = bytes.toUpper();
    return upper.contains("<!DOCTYPE") || upper.contains("<!ENTITY");
}
inline QString xmlError(const QXmlStreamReader& parser, QByteArrayView raw) {
    auto line = parser.lineNumber();
    auto column = qMax<qint64>(0, parser.columnNumber() - 1);
    // Qt consumes a newline while rejecting a double dash inside a comment.
    // Report the invalid character at its physical position, as Expat does.
    if (parser.error() == QXmlStreamReader::NotWellFormedError && !column && line > 1) {
        const auto previous = QString::fromUtf8(raw).section('\n', line - 2, line - 2);
        const auto text = previous.endsWith('\r') ? previous.chopped(1) : previous;
        if (text.endsWith("--")) {
            --line;
            column = text.toUcs4().size();
        }
    }
    const auto label = parser.error() == QXmlStreamReader::NotWellFormedError ?
        QString("not well-formed (invalid token)") : parser.errorString();
    return label + QString(": line %1, column %2").arg(line).arg(column);
}
}
