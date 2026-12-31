#pragma once
#include "archives.h"
#include "generator_inputs.h"
#include "records.h"
#include <any>
#include <memory>

namespace research::compat {
inline QJsonArray strings(const QStringList& names) { return QJsonArray::fromStringList(names); }
inline QStringList sorted(const QSet<QString>& names) {
    auto result = names.values();
    std::sort(result.begin(), result.end());
    return result;
}
inline QJsonValue nullable(const QString& value) { return value.isNull() ? QJsonValue() : QJsonValue(value); }
QString normalized(QString path);

struct Findings {
    QList<QJsonObject> rows;
    void add(const QString& level, const QString& rule, const QString& subject, QJsonObject details = {});
    QJsonArray ordered(QJsonObject& counts);
};

// One cache belongs to one immutable PhysicalIndex, so the indexed file
// identity also fixes the path, size and modification stamp across profiles.
// Cache only owned parsed values, never pointers into transient mappings.
struct AssetKey {
    const PhysicalFile* file;
    QString kind, name;
    qsizetype limit;
    bool operator==(const AssetKey&) const = default;
    friend size_t qHash(const AssetKey& k, size_t seed = 0) noexcept {
        return qHashMulti(seed, k.file, k.kind, k.name, k.limit);
    }
};
struct Parsed {
    std::any value;
    QString error;
    template<class T> const T* as() const {
        if (!error.isEmpty()) return nullptr;
        return std::any_cast<const std::shared_ptr<T>&>(value).get();
    }
};
using Cache = QHash<AssetKey, Parsed>;
struct Location {
    QString archive;
    Member member;
};

class Assets {
    Cache& cache;
    std::optional<LocalFolder> parent;
    QHash<QString, std::shared_ptr<LocalMapping>> opened;
    QHash<QString, QJsonObject> queries;
    void indexAsset(const QString& path);
    QByteArray payload(const Location& item);
    std::optional<ArchiveInput> lookup(const QString& path);
    void enrich(QJsonObject& pg, GeneratorEvidence& evidence);
    void mountedMatches(QJsonObject& row, qint64 priority, GeneratorEvidence& evidence);

    template<class Parser>
    const Parsed& decode(const QString& kind, Provider source, Parser parse, const QString& name = {},
                         qsizetype limit = -1, const Location* location = nullptr) {
        using T = std::invoke_result_t<Parser, Bytes>;
        static_assert(!std::is_same_v<T, Bytes> && !std::is_reference_v<T>);
        const AssetKey key{source.file, kind, name, limit};
        const auto existing = cache.constFind(key);
        if (existing != cache.cend()) return *existing;
        Parsed parsed;
        try {
            if (location) {
                const QByteArray data = payload(*location);
                if (data.size() > limit) fail("oversized archive payload");
                parsed.value = std::make_shared<T>(parse(Bytes(data)));
            } else {
                if (limit >= 0 && source.file->size > limit) fail("oversized loose file");
                LocalMapping view(physicalPath(path(source)), source.file->size, source.file->modified, &parent);
                parsed.value = std::make_shared<T>(parse(view.bytes()));
                view.verify();
            }
        } catch (const std::runtime_error& e) {
            parsed.error = QString::fromUtf8(e.what());
        }
        return *cache.insert(key, std::move(parsed));
    }
public:
    const PhysicalIndex& index;
    const Projection& profile;
    Findings& findings;
    ProviderMap files;
    QStringList scripts, meshes, animations, dlls, distributions, configs, order;
    QHash<QString, QList<Location>> locations;
    QJsonObject mounts, coverage, multiple;
    QMap<std::pair<QString, QString>, QSet<QString>> limits;
    qsizetype roots = 0;
    Assets(const PhysicalIndex&, const Projection&, Cache&, Findings&);
    void mount(const QJsonObject& saved, const QStringList& active, PinnedInputs&);
    void verify() const;
    QString path(Provider p) const { return index.sources.at(p.layer).filePath(*p.file); }
    const QString& source(Provider p) const { return index.sources.at(p.layer).name; }
    const Provider& winner(const QString& key) const;
    bool contains(const QString& name) const { return files.chains.contains(name) || locations.contains(name); }
    std::pair<QString, QString> modSource(const QString& key) const;
    QJsonObject report();
    MeshArchives archiveReader();

    template<class Parser>
    const auto* read(const QString& kind, Provider sourceFile, Parser parse) {
        using T = std::invoke_result_t<Parser, Bytes>;
        const auto& result = decode(kind, sourceFile, parse);
        const T* value = result.as<T>();
        if (!value)
            findings.add(kind == "inventory" ? "review" : "gap", "unreadable_" + kind,
                         sourceFile.file->relative.section('/', -1),
                         {{"provider", source(sourceFile)}, {"reason", result.error}});
        return value;
    }

    template<class Parser>
    auto extract(const QString& path, const QString& kind, Parser parse, qsizetype limit = 16 << 20,
                 bool archiveOnly = false, const QString& member = {}) -> const std::invoke_result_t<Parser, Bytes>* {
        const auto name = normalized(path);
        const auto* loose = archiveOnly ? nullptr : files.first(name);
        const Location* location = nullptr;
        if (!loose) {
            const auto it = locations.constFind(name);
            if (it == locations.cend()) return nullptr;
            if (member.isEmpty()) {
                if (it->size() > 1) increment(multiple, kind);
                location = &it->last();
            } else {
                for (const auto& item : *it)
                    if (item.archive == member) { location = &item; break; }
                if (!location) return nullptr;
            }
        }
        const auto provider = loose ? *loose : winner(location->archive);
        const auto& value = decode(kind, provider, parse, name, limit, location);
        if (!value.error.isEmpty()) {
            limits[{kind, value.error}].insert(name);
            return nullptr;
        }
        increment(coverage, kind + (loose ? "Loose" : "Archive"));
        return value.template as<std::invoke_result_t<Parser, Bytes>>();
    }
};
}
