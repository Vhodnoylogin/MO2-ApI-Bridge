#pragma once
#include "profile_layers.h"
#include "text.h"
#include <functional>
#include <optional>

namespace research {
inline constexpr auto bodySlideRoot = "calientetools/bodyslide/";
inline constexpr auto pgManifest = "parallaxgen_diff.json";
inline constexpr auto ostimRoot = "skse/plugins/ostim/scenes/";
inline constexpr auto activeModules = "pandora_engine/activemods.json";
inline constexpr auto previousOutput = "pandora_engine/previousoutput.txt";

bool generatorModule(const QString& key);
bool generatorInput(const QString& key);
bool pluginFile(const QString& key);
QString booleanText(bool value);
QString listText(const QStringList& list);
QString physicalPath(const QString& indexedPath);
void increment(QJsonObject& counts, const QString& name, qint64 amount = 1);

struct Provider {
    qsizetype layer;
    const PhysicalFile* file;
};

// JSON objects are unordered in Qt. Preserve the reference's first-encounter
// order separately wherever it determines array positions or fingerprints.
struct ProviderMap {
    QStringList keys;
    QHash<QString, QList<Provider>> chains;
    void add(const QString& key, Provider ref);
    const Provider* first(const QString& key) const;
};

struct ArchiveInput {
    quint32 crc;
    QString archive;
};

class GeneratorEvidence;
struct MeshArchives {
    std::function<std::optional<ArchiveInput>(const QString&)> lookup;
    std::function<void(QJsonObject&, GeneratorEvidence&)> enrich;
};

class GeneratorEvidence {
    QHash<QString, qsizetype> docOffsets;
    QJsonArray docs;
    QJsonArray bindings();
    QJsonObject settings();
    void collect();
public:
    const PhysicalIndex& index;
    const Projection& profile;
    const QJsonObject saved, record;
    PinnedInputs& pins;
    bool projectionComplete, alternativesComplete;
    QJsonArray issues, alternatives, findings;
    QList<qsizetype> ordered;
    QList<QJsonObject> layers;
    ProviderMap files, inactive;
    QSet<QString> archiveNames;
    GeneratorEvidence(const PhysicalIndex&, const Projection&, const QJsonObject& saved,
                      const QJsonObject& record, PinnedInputs&);
    const Layer& source(Provider p) const { return index.sources.at(p.layer); }
    const QJsonObject& layer(Provider p) const { return layers.at(p.layer); }
    QString path(Provider p) const;
    void finding(const QString& rule, const QString& subject, const QString& detail, QJsonObject extra = {});
    void issue(const QString& path, const QString& reason, const QString& kind = "invalid", bool alternative = false);
    std::optional<QByteArray> read(const QString& path, bool optional = false,
                                  int limit = 16 * 1024 * 1024, bool alternative = false);
    QJsonValue json(const QString& path, QStringList* keys = nullptr, bool scene = false);
    QJsonObject inspect(const MeshArchives& archives = {});
};

QJsonObject generatorReport(const QJsonObject& saved, const QString& name);
QJsonObject parallax(GeneratorEvidence& ev, const MeshArchives&);
QJsonObject meshProvider(const QJsonObject& layer, QJsonValue crc,
                         const QString& archive = {}, const QString& relation = {});
QJsonObject bodySlide(GeneratorEvidence& ev, const QJsonObject& settings);
std::pair<QJsonObject, QJsonObject> behaviors(GeneratorEvidence& ev, const QJsonArray& bindings);
}
