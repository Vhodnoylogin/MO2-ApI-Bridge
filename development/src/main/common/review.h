#pragma once
#include "forms.h"
#include <functional>

namespace research::compat {
QJsonObject meshes(Assets&, const Content&);
QJsonObject configurations(Assets&, const Forms&);

// Manager-specific evidence is optional. Absence is not a successful check.
struct ReviewInput {
    bool vr;
    QJsonObject record;
    ArchivePlan archives;
    QJsonObject packages;
    std::function<QJsonObject(QJsonObject&)> inspectInstallers;
    std::function<QJsonObject(const QJsonObject&)> inspectGenerators;
};

QJsonObject review(Assets&, const ReviewInput&);
void collectAdvice(const Findings&, QJsonObject& advice);
}
