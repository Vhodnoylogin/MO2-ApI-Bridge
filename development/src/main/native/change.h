#pragma once
#include "operations.h"
#include <functional>

namespace bridge {
inline constexpr auto RiskKey = "iUnderstandTheRisk";
inline constexpr auto RiskValue = "yes-I-read-the-docs-and-accept-irreversible-changes";

// One authenticated operation with an exclusive lease until the host action
// settles. The child job, not the HTTP connection, owns the lease.
struct Change {
    QString route, op, profile, profiles, boot, instance, docs;
    QJsonObject args, hints;
    Catalog messages;
    Record record;
    MutationGate::Hold lease;
    std::function<void()> check;

    QJsonObject danger() const;
    void requireInteger(const QString& field) const;
    void requireProfile(const QString& observed) const;
};

QJsonValue refusal(const QJsonValue& busy, const QString& key, const Catalog& messages);
}
