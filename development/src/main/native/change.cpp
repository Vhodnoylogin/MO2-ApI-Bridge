#include "session.h"
#include "json_wire.h"
#include <QDir>
#include <QPointer>

namespace bridge {
QJsonValue refusal(const QJsonValue& value, const QString& key, const Catalog& messages) {
    if (value.isNull()) return QJsonValue::Null;
    const auto busy = value.toObject();
    QString why;
    if (!busy.value("app").toString().isEmpty())
        why = messages("busy.why", {{"app", busy.value("app").toString()}});
    else if (!busy.value("processScanComplete").toBool()) why = messages("busy.whyProcessScan");
    else {
        QStringList paths;
        for (const auto& name : busy.value("mo2Run").toArray()) paths.append(name.toString());
        why = messages("busy.whyUnknown", {{"run", paths.isEmpty() ? "-" : paths.join(", ")}});
    }
    return QJsonObject{{"applied", false}, {"busy", true}, {"running", busy}, {"blocked", messages(key)}, {"why", why}};
}


QJsonObject Change::danger() const {
    if (args.value(RiskKey) == RiskValue) return {};
    return {{"op", op}, {"applied", false}, {"reason", "danger"}, {"blocked", messages("op." + op)},
            {"why", messages("danger.why", {{"key", RiskKey}})}, {"docs", docs}};
}
void Change::requireInteger(const QString& field) const {
    const auto value = args.value(field);
    if (!value.isDouble() || floatToken(value, hints.value(field)))
        throw std::invalid_argument(("Expected an integer for " + field).toStdString());
}
void Change::requireProfile(const QString& observed) const {
    check();
    if (observed != profile) throw std::invalid_argument("Profile or Bridge state changed");
}

QFuture<http::Reply> Session::change(const http::Request& request, const Record& record) {
    const auto path = request.path;
    const auto op = host.changes.value(path);
    auto lease = mutations.acquire(op, options.boot);
    if (!lease) {
        return ready({200, QJsonObject{{"op", op}, {"applied", false}, {"reason", "mutationBusy"},
            {"why", options.messages("err.mutationBusy")}, {"blocked", options.messages("op." + op)},
            {"mutation", mutations.current()}}});
    }
    const auto hints = numberHints(request.rawBody).toObject();
    return jobs.submitAsync([this, op, path, args = request.args, hints, record, lease] {
        if (stopping || !mutations.active(lease, options.boot)) throw std::invalid_argument("Bridge stopping");
        const auto ping = host.ping();
        const auto busy = refusal(ping.value("busy"), "op." + op, options.messages);
        if (!busy.isNull()) {
            auto blocked = busy.toObject();
            blocked.insert("op", op);
            blocked.insert("reason", "busy");
            return ready({200, blocked});
        }
        if (!ping.value("ok").toBool() || !ping.value("busyKnown").toBool())
            throw std::invalid_argument("MO2 busy or game unknown");
        const auto profile = host.profile();
        expected(args, profile);
        const auto check = [self = QPointer<Session>(this), lease] {
            if (!self || self->stopping || !self->mutations.active(lease, self->options.boot))
                throw std::invalid_argument("Bridge session changed");
            const auto roots = self->host.roots({});
            if (QDir::fromNativeSeparators(roots.value("profiles").toString()).compare(
                    QDir::fromNativeSeparators(self->options.profiles), Qt::CaseInsensitive))
                throw std::invalid_argument("MO2 profiles root changed. Restart Bridge.");
        };
        check();
        const Change context{path, op, profile, options.profiles, options.boot, options.instance, options.docs,
                             args, hints, options.messages, record, lease, check};
        return host.write(context).then([op](QJsonObject result) {
            if (!result.contains("op")) result.insert("op", op);
            if (!result.contains("applied")) result.insert("applied", true);
            return http::Reply{200, result};
        });
    }, options.uiMs, record, lease);
}
}
