#pragma once
#include <QJsonObject>
#include <QMap>
#include <QSet>
#include <QStringList>
#include <optional>

namespace bridge::environment {
inline constexpr auto SelectionSchema = "se-reduction/1";

struct Selection {
    QSet<QString> mods, plugins;
    static Selection parse(const QJsonValue& policy);
};

// The mod list on disk runs from highest priority to lowest. Active plugin
// rows use the game's load order. The two lists are never sorted by name.
struct Activation {
    QStringList mods, plugins;
    QSet<QString> registeredPlugins;
    bool operator==(const Activation&) const = default;
};

class Reduction {
    QStringList mods, plugins, primary, required, extra;
    QMap<QString,QString> primaryNames;
    QJsonObject sourceHashes, projectedHashes;
    std::optional<Activation> observed;
public:
    static Reduction apply(QMap<QString,QByteArray>& documents, const Selection& selection,
                           const QJsonObject& hashes, const QStringList& primaryPlugins);
    void confirm(const Activation& active, const QStringList& primaryPlugins);
    void checkRewrite(const QString& file, const QByteArray& raw) const;
    void describe(QJsonObject& receipt) const;
};
}
