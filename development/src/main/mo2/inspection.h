#pragma once
#include "review.h"
#include "generator_inputs.h"

namespace research::compat {
class MoAssets final : public Assets {
    QHash<QString, QJsonObject> queries;
    std::optional<ArchiveInput> lookup(const QString& path);
    void enrich(QJsonObject& pg, GeneratorEvidence& evidence);
    void mountedMatches(QJsonObject& row, qint64 priority, GeneratorEvidence& evidence);

public:
    using Assets::Assets;
    MeshArchives archiveReader();
};

struct Installers {
    QHash<QString, QJsonObject> metadata;
    QHash<QString, std::optional<QMap<QString, QString>>> packages;
    QJsonObject inspect(Assets&, PinnedInputs&, const QString& downloads, QJsonObject& providers);
};

QJsonObject generators(MoAssets&, const PhysicalIndex&, const QJsonObject& saved, const QJsonObject& record,
                       PinnedInputs&, const QJsonObject& providers);
QJsonObject compatibility(const QJsonObject& saved);
}
