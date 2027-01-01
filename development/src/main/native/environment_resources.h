#pragma once
#include "environment_input.h"

namespace bridge::environment {
inline constexpr auto ResourceSchema = "mo2-environment-resources/1";
inline constexpr auto StagingSchema = "registered-overwrite/1";
inline constexpr auto DevBenchConfig = "SKSE/Plugins/devbench/config.json";
inline constexpr auto MaxConfigBytes = 1 << 20;
inline constexpr auto CalibrationSchema = "registered-preferences/1";

struct Resource {
    QString id, kind, source, sha256, destination, beforeSha256;
    bool operator==(const Resource&) const = default;
    static bool pluginDestination(const QString& path);
    QJsonObject describe() const;
    research::FileStamp verify(QByteArray* bytes = nullptr) const;
};

// Read only for an explicit inventory or resource request. A missing or
// malformed registry never disables ordinary environment preparation.
class Registry {
    QString path, sha;
    QMap<QString, Resource> entries;
public:
    static bool validId(const QString& id);
    static Registry load(const QString& directory);
    static QJsonObject inventory(const QString& directory);
    Resource find(const QString& kind, const QString& id, const QString& hash) const;
    QString devBenchBackup() const;
    void recheck() const;
};

class Calibration {
    Resource source;
    research::FileStamp original{};
    QString height, before, prepared;
    bool present = false;
public:
    static Calibration read(const Registry& registry, const QJsonObject& request);
    void remember(const QMap<QString,QByteArray>& inputs);
    QMap<QString,QString> settings() const;
    void record(const QByteArray& preferences);
    void checkPreferences(const QByteArray& preferences) const;
    void checkSource() const;
    QJsonObject receipt() const;
};
}
