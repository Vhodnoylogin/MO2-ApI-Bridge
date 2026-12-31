#include "request_values.h"
#include <QJsonArray>
#include <QJsonDocument>
#include <cmath>
#include <stdexcept>

namespace bridge::input {
[[noreturn]] void invalid(const QString& reason) { throw std::invalid_argument(reason.toStdString()); }
QString repr(const QJsonValue& value) {
    if (value.isBool()) return value.toBool() ? "True" : "False";
    if (value.isUndefined() || value.isNull()) return "None";
    if (value.isString()) {
        auto text = value.toString();
        const QChar delim = text.contains('\'') && !text.contains('"') ? '"' : '\'';
        return delim + text.replace("\\", "\\\\").replace(delim, '\\' + QString(delim))
            .replace('\n', "\\n").replace('\r', "\\r").replace('\t', "\\t") + delim;
    }
    const auto bytes = QJsonDocument(QJsonArray{value}).toJson(QJsonDocument::Compact);
    return QString::fromUtf8(bytes.mid(1, bytes.size() - 2));
}
bool flag(const QJsonObject& body, const QString& key, const Catalog& messages, bool fallback) {
    const auto value = body.value(key);
    if (value.isUndefined() || value.isNull()) return fallback;
    if (value.isBool()) return value.toBool();
    if (value.isDouble() && value.toVariant().typeId() != QMetaType::Double) {
        const auto n = value.toInteger(-1);
        if (n == 0 || n == 1) return bool(n);
    }
    if (value.isString()) {
        const auto v = value.toString().trimmed().toLower();
        if (v == "true" || v == "yes" || v == "on" || v == "1") return true;
        if (v == "false" || v == "no" || v == "off" || v == "0") return false;
    }
    invalid(messages("err.badFlag", {{"key", key}, {"value", repr(value)}}));
}

// One element of subprocess.list2cmdline. MO2 concatenates the received list
// with spaces and expects quoting of each literal argv value at this boundary.
QString windowsArgument(const QString& value) {
    const bool wrap = value.isEmpty() || value.contains(' ') || value.contains('\t');
    QString quoted;
    if (wrap) quoted += '"';
    qsizetype slashes = 0;
    for (const auto ch : value) {
        if (ch == '\\') { ++slashes; continue; }
        quoted += QString(ch == '"' ? 2 * slashes + 1 : slashes, '\\');
        quoted += ch;
        slashes = 0;
    }
    quoted += QString(wrap ? slashes * 2 : slashes, '\\');
    if (wrap) quoted += '"';
    return quoted;
}

QJsonObject runRequest(const QJsonObject& body, const Catalog& messages, int waitSeconds) {
    const bool wait = flag(body, "wait", messages);
    const auto binary = body.value("binary").toString();
    if (binary.trimmed().isEmpty() || binary.contains(QChar::Null)) invalid(messages("err.needBinary"));
    const auto cwd = body.value("cwd").toString();
    const bool literal = body.contains("argv");
    const auto array = body.value(literal ? "argv" : "args");
    if ((body.contains("cwd") && !body.value("cwd").isString()) || cwd.contains(QChar::Null) ||
        (literal && body.contains("args")) || (!array.isArray() && !array.isUndefined()))
        invalid(messages("err.runArgv"));
    QJsonArray args;
    for (const auto& arg : array.toArray()) {
        if (!arg.isString() || arg.toString().contains(QChar::Null)) invalid(messages("err.runArgv"));
        args.append(literal ? windowsArgument(arg.toString()) : arg.toString());
    }
    QJsonValue timeout = QJsonValue::Null;
    if (wait) {
        const auto v = body.value("timeout");
        double seconds = waitSeconds;
        bool ok = true;
        if (v.isString() && !v.toString().isEmpty()) seconds = v.toString().toDouble(&ok);
        else if (v.isDouble() && v.toDouble()) seconds = v.toDouble();
        else if (v.isBool() && v.toBool()) seconds = 1;
        else if ((v.isArray() && !v.toArray().isEmpty()) || (v.isObject() && !v.toObject().isEmpty())) ok = false;
        if (!ok || !std::isfinite(seconds) || seconds > 4294967294.0 / 1000) invalid(messages("err.runTimeout"));
        timeout = qMax(0., seconds);
    }
    QJsonObject request{{"binary", binary}, {"args", args}, {"cwd", cwd}, {"wait", wait}, {"timeout", timeout}};
    if (literal) request.insert("argv", array);
    return request;
}
}
