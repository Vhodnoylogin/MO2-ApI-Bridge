#include "http_input.h"
#include <QJsonArray>
#include <QJsonDocument>
#include <QUrl>
#include <algorithm>
#include <cmath>
#include <limits>

namespace bridge::http {
namespace {
bool equalToken(QByteArrayView given, QByteArrayView wanted) {
    if (wanted.isEmpty() || given.size() != wanted.size()) return false;
    volatile unsigned difference = 0;
    for (qsizetype i = 0; i < wanted.size(); ++i)
        difference = difference | unsigned(uchar(given[i]) ^ uchar(wanted[i]));
    return !difference;
}

QJsonObject queryArgs(const QByteArray& raw, bool strict) {
    QMap<QString, QJsonArray> values;
    for (auto entry : raw.split('&')) {
        const auto pos = entry.indexOf('=');
        if (pos < 0 || pos + 1 == entry.size()) {
            if (strict) return {}; // An empty selector must not hide a duplicate in a binding.
            continue;
        }
        entry.replace('+', ' ');
        values[QUrl::fromPercentEncoding(entry.left(pos))].append(QUrl::fromPercentEncoding(entry.mid(pos + 1)));
    }
    QJsonObject result;
    for (auto i = values.cbegin(); i != values.cend(); ++i) result.insert(i.key(), i.value());
    return result;
}

bool headerName(char ch) {
    return (ch >= '0' && ch <= '9') || (ch >= 'A' && ch <= 'Z') || (ch >= 'a' && ch <= 'z') ||
        QByteArrayView("!#$%&'*+-.^_~|").contains(ch) || ch == 96;
}

const char* reason(int code) {
    switch (code) {
    case 200: return "OK";
    case 202: return "Accepted";
    case 400: return "Bad Request";
    case 403: return "Forbidden";
    case 404: return "Not Found";
    case 408: return "Request Timeout";
    case 409: return "Conflict";
    case 413: return "Request Entity Too Large";
    case 414: return "Request-URI Too Long";
    case 431: return "Request Header Fields Too Large";
    case 500: return "Internal Server Error";
    case 501: return "Not Implemented";
    case 503: return "Service Unavailable";
    case 504: return "Gateway Timeout";
    default: return "Bridge";
    }
}
}

Limits Limits::from(const QJsonObject& http) {
    Limits result;
    const auto setting = [&](const char* key, int& target, int scale = 1) {
        const auto value = http.value(key);
        const double n = value.isString() ? value.toString().toDouble() : value.toDouble();
        if (std::isfinite(n) && n > 0 && n <= double(std::numeric_limits<int>::max()) / scale &&
            (scale != 1 || std::floor(n) == n)) target = int(std::ceil(n * scale));
    };
    setting("maxHandlers", result.maxHandlers);
    setting("maxBodyBytes", result.maxBodyBytes);
    setting("headerTimeoutSec", result.headerMs, 1000);
    setting("bodyTimeoutSec", result.bodyMs, 1000);
    return result;
}

Reply Reply::error(int status, const QString& message, const QString& code) {
    QJsonObject result{{"error", message}};
    if (!code.isEmpty()) result.insert("code", code);
    return {status, result};
}

Reply Input::problem(int status, const char* key, const char* code) const {
    return Reply::error(status, settings.messages(key), code);
}

Reply Input::timeout() const {
    return problem(408, body() ? "http.bodyTimeout" : "http.headerTimeout", "requestTimeout");
}

Reply Input::incomplete() const {
    return problem(400, body() ? "http.incompleteBody" : "http.invalidRequest");
}

const char* Input::access() const {
    if (!authorized) return nullptr;
    if (request.access == Access::Observer) return "observer";
    return request.access == Access::Research ? "research" : "full";
}

std::optional<Reply> Input::headers(const QByteArray& head) {
    const auto invalid = [&] { return problem(400, "http.invalidRequest"); };
    if (head.contains('\0')) return invalid();
    auto lines = head.split('\n');
    if (lines.size() > 100) return problem(431, "http.invalidRequest");
    const auto first = lines.takeFirst().trimmed().simplified().split(' ');
    if (first.size() != 3 || !first[1].startsWith('/') ||
        (first[2] != "HTTP/1.1" && first[2] != "HTTP/1.0")) return invalid();
    auto target = first[1];
    if (const auto end = target.indexOf('#'); end >= 0) target.truncate(end);
    if (const auto pos = target.indexOf('?'); pos >= 0) {
        query = target.mid(pos + 1);
        target.truncate(pos);
    }
    request.path = QString::fromLatin1(target);
    request.post = first[0] == "POST";
    bool hasLength = false, transfer = false;
    QByteArray token, length("0");
    int credentials = 0;
    for (auto line : std::as_const(lines)) {
        if (line.endsWith('\r')) line.chop(1);
        const auto pos = line.indexOf(':');
        if (pos <= 0 || line.contains('\r') ||
            !std::all_of(line.cbegin(), line.cbegin() + pos, headerName)) return invalid();
        const auto key = line.left(pos).toLower();
        if (key == "transfer-encoding") transfer = true;
        if (key == "x-token") {
            token = line.mid(pos + 1);
            qsizetype offset = 0;
            while (offset < token.size() && (token.at(offset) == ' ' || token.at(offset) == '\t')) ++offset;
            token.remove(0, offset);
            ++credentials;
        }
        if (key == "content-length") {
            if (hasLength) return problem(400, "http.contentLength");
            hasLength = true;
            length = line.mid(pos + 1).trimmed();
        }
    }
    if (transfer) return problem(400, "http.transferEncoding");
    if (length.isEmpty() || !std::all_of(length.cbegin(), length.cend(),
            [](char c) { return c >= '0' && c <= '9'; })) return problem(400, "http.contentLength");
    qint64 size = 0;
    for (char ch : std::as_const(length)) {
        size = size * 10 + (ch - '0');
        if (size > settings.limits.maxBodyBytes) return problem(413, "http.bodyTooLarge", "bodyTooLarge");
    }
    if (!request.post && first[0] != "GET") return problem(501, "http.invalidRequest");
    const auto& routes = request.post ? settings.post : settings.get;
    const bool full = equalToken(token, settings.token);
    const bool research = equalToken(token, settings.researchToken);
    // The local queue never needs a mutation, general Research or operation log access.
    const bool observer = equalToken(token, settings.observerToken) && !request.post &&
        routes.contains(request.path) && (request.path == "/session" || request.path == "/ping" ||
                                          request.path == "/launch/status");
    if (credentials != 1 || (!full && !observer && !(research && routes.value(request.path) == Access::Research)))
        return Reply::error(403, settings.messages("err.token"));
    authorized = true;
    request.access = full ? Access::Full : observer ? Access::Observer : Access::Research;
    expected = request.post ? size : 0;
    return std::nullopt;
}

Input::Outcome Input::feed(QByteArrayView bytes) {
    pending.append(bytes);
    if (!body()) {
        // Scan each byte once. The delimiter may cross read boundaries.
        qsizetype split = -1;
        for (; cursor < pending.size(); ++cursor) {
            if (cursor >= 65536) return problem(pending.indexOf('\n') < 0 ? 414 : 431, "http.invalidRequest");
            if (pending.at(cursor) != '\n') continue;
            if (cursor >= 3 && QByteArrayView(pending).sliced(cursor - 3, 3) == "\r\n\r") {
                split = cursor - 3;
                break;
            }
            if (cursor && pending.at(cursor - 1) == '\n') {
                split = cursor - 1;
                break;
            }
        }
        if (split < 0) return {};
        if (auto refusal = headers(pending.left(split))) return *refusal;
        pending.remove(0, cursor + 1);
    }
    if (pending.size() < expected) return {};
    bool object = true;
    if (!request.post) {
        request.args = queryArgs(query, request.path == "/operations" || request.path == "/launch/status");
    } else if (expected) {
        pending.truncate(expected);
        if (pending.startsWith("\xef\xbb\xbf")) pending.remove(0, 3);
        // Accept valid JSON scalars here so the route can report the same
        // object-only error as the existing API, distinct from malformed JSON.
        const auto wrapper = QJsonDocument::fromJson("[" + pending + "]").array();
        if (wrapper.size() != 1) return problem(400, "http.invalidJson");
        object = wrapper.first().isObject();
        request.args = wrapper.first().toObject();
        request.rawBody = std::move(pending);
    }
    pending.clear();
    if (!(request.post ? settings.post : settings.get).contains(request.path)) {
        return Reply{404, QJsonObject{{"error", settings.messages("err.noRoute")},
            {"get", QJsonArray::fromStringList(settings.get.keys())},
            {"post", QJsonArray::fromStringList(settings.post.keys())}}};
    }
    if (!object) return problem(400, "err.operationBody");
    return std::move(request);
}

QByteArray response(const Reply& reply, const char* access) {
    const auto body = reply.payload.isArray() ? QJsonDocument(reply.payload.toArray()).toJson(QJsonDocument::Compact) :
        reply.payload.isObject() ? QJsonDocument(reply.payload.toObject()).toJson(QJsonDocument::Compact) :
        QJsonDocument(QJsonArray{reply.payload}).toJson(QJsonDocument::Compact).sliced(1).chopped(1);
    auto header = "HTTP/1.0 " + QByteArray::number(reply.status) + ' ' + reason(reply.status) + "\r\n";
    if (access) header += QByteArray("X-Bridge-Access: ") + access + "\r\n";
    header += "Content-Type: application/json; charset=utf-8\r\nConnection: close\r\nContent-Length: ";
    return header + QByteArray::number(body.size()) + "\r\n\r\n" + body;
}
}
