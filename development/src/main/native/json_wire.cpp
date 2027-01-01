#include "json_wire.h"
#include "text.h"
#include <QJsonArray>
#include <QJsonDocument>
#include <QJsonObject>
#include <QVariant>
#include <charconv>
#include <cmath>
#include <stdexcept>

namespace bridge {
namespace {
QByteArray quoted(const QString& text) {
    return QJsonDocument(QJsonArray{text}).toJson(QJsonDocument::Compact).sliced(1).chopped(1);
}

QByteArray floating(double value) {
    if (!std::isfinite(value)) throw std::invalid_argument("Nonfinite JSON value");
    char output[64];
    const auto [end, error] = std::to_chars(output, output + sizeof output, value, std::chars_format::scientific);
    if (error != std::errc{}) throw std::invalid_argument("Invalid JSON number");
    const QByteArray scientific(output, end - output);
    const auto e = scientific.indexOf('e');
    const int exponent = scientific.mid(e + 1).toInt();
    if (exponent < -4 || exponent >= 16) return scientific;
    const bool minus = scientific.startsWith('-');
    auto digits = scientific.mid(minus, e - minus).replace(".", "");
    const int point = exponent + 1;
    if (point <= 0) digits = "0." + QByteArray(-point, '0') + digits;
    else if (point >= digits.size()) digits += QByteArray(point - digits.size(), '0') + ".0";
    else digits.insert(point, '.');
    return minus ? "-" + digits : digits;
}

// QJsonValue folds integral doubles into integers. Parse a parallel object
// containing the original number spelling only when a spelling can be lost.
// Qt still validates the grammar and handles key escapes and duplicates.
QJsonValue numberTokens(QByteArrayView bytes) {
    QByteArray copy;
    qsizetype begin = 0;
    bool inString = false;
    for (qsizetype i = 0; i < bytes.size(); ++i) {
        const auto ch = bytes.at(i);
        if (inString && ch == '\\') { ++i; continue; }
        if (ch == '"') { inString = !inString; continue; }
        if (inString || !((ch >= '0' && ch <= '9') || ch == '-')) continue;
        const auto start = i;
        while (i + 1 < bytes.size() && QByteArrayView("-+0123456789eE.").contains(bytes.at(i + 1))) ++i;
        const auto token = bytes.sliced(start, i - start + 1);
        if (token.size() < 16 && !token.contains('.') && !token.contains('e') && !token.contains('E')) continue;
        copy.append(bytes.sliced(begin, start - begin)).append('"').append(token).append('"');
        begin = i + 1;
    }
    if (!begin) return {};
    copy.append(bytes.sliced(begin));
    const auto shape = QJsonDocument::fromJson(copy);
    if (shape.isObject()) return shape.object();
    if (shape.isArray()) return shape.array();
    throw std::invalid_argument("Invalid JSON source");
}

void write(QByteArray& out, const QJsonValue& value, const QJsonValue& tokens) {
    if (value.isObject()) {
        const auto object = value.toObject(), hints = tokens.toObject();
        // Python orders Unicode scalar values. QString's UTF-16 order differs
        // for supplementary letters above BMP private-use characters.
        auto keys = object.keys();
        std::sort(keys.begin(), keys.end(), [](const QString& a, const QString& b) {
            return a.toUtf8() < b.toUtf8();
        });
        out += '{';
        bool first = true;
        for (const auto& key : std::as_const(keys)) {
            if (!first) out += ',';
            first = false;
            out += quoted(key);
            out += ':';
            write(out, object.value(key), hints.value(key));
        }
        out += '}';
    } else if (value.isArray()) {
        const auto items = value.toArray(), hints = tokens.toArray();
        out += '[';
        for (qsizetype i = 0; i < items.size(); ++i) {
            if (i) out += ',';
            write(out, items.at(i), hints.at(i));
        }
        out += ']';
    } else if (value.isBool()) out += value.toBool() ? "true" : "false";
    else if (value.isString()) out += quoted(value.toString());
    else if (value.isDouble()) {
        const auto original = tokens.toString().toLatin1();
        if (!original.isEmpty()) {
            if (original.contains('.') || original.contains('e') || original.contains('E'))
                out += floating(original.toDouble());
            else out += original;
        } else if (value.toVariant().typeId() == QMetaType::Double) out += floating(value.toDouble());
        else out += QByteArray::number(value.toInteger());
    } else out += "null";
}
}

QJsonValue numberHints(QByteArrayView source) { return numberTokens(source); }
bool floatToken(const QJsonValue& value, const QJsonValue& hint) {
    if (!value.isDouble()) return false;
    const auto original = hint.toString();
    return value.toVariant().typeId() == QMetaType::Double || original.contains('.') ||
           original.contains('e', Qt::CaseInsensitive);
}
QByteArray compactJson(const QJsonValue& value, QByteArrayView source) {
    QByteArray out;
    write(out, value, numberTokens(source));
    return out;
}
QString fingerprint(const QJsonValue& value, QByteArrayView source) {
    return research::sha256(compactJson(value, source));
}
}
