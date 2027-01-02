#pragma once
#include "http_server.h"
#include <optional>
#include <variant>

namespace bridge::http {
class Input {
    const Settings& settings;
    QByteArray pending;
    qsizetype cursor = 0, expected = -1;
    Request request;
    QByteArray query;
    bool authorized = false;
    std::optional<Reply> headers(const QByteArray& head);
    Reply problem(int status, const char* key, const char* code = "badRequest") const;
public:
    explicit Input(const Settings& settings) : settings(settings) {}
    bool body() const { return expected >= 0; }
    const char* access() const;
    // A completed request and a refusal are both terminal. There is no
    // keep-alive or pipelining, as in the 2.7 HTTP/1.0 handler.
    using Outcome = std::variant<std::monostate, Request, Reply>;
    Outcome feed(QByteArrayView bytes);
    Reply timeout() const;
    Reply incomplete() const;
};
QByteArray response(const Reply& reply, const char* access);
}
