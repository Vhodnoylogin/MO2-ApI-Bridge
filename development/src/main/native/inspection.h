#pragma once
#include "forms.h"

namespace research::compat {
struct Installers {
    QHash<QString, QJsonObject> metadata;
    QHash<QString, std::optional<QMap<QString, QString>>> packages;
    QJsonObject inspect(Assets&, PinnedInputs&, const QString& downloads, QJsonObject& providers);
};

QJsonObject meshes(Assets&, const Content&);
QJsonObject configurations(Assets&, const Forms&);
QJsonObject generators(Assets&, const QJsonObject& saved, const QJsonObject& record,
                       PinnedInputs&, const QJsonObject& providers);
QJsonObject compatibility(const QJsonObject& saved);
}
