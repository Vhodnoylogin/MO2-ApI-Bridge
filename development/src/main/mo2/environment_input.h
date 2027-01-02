#pragma once
#include "local_input.h"
#include "programs.h"
#include <QSet>

namespace bridge::environment {
inline constexpr auto Schema = "mo2-environment/1";
inline constexpr auto Builder = "RootBuilder";
inline constexpr auto Dna = "RootDNA";
inline constexpr auto Watchdog = "FileWatchdog";

// No paths come from HTTP. Copy manager state while on Qt, then move only
// values into the filesystem worker. All paths use local Windows spelling.
struct Layout {
    QString instance, boot, profile, profiles, game, gameId, version;
    QString plugins, hostExe, mods, overwrite;
    QString loaderName; // fixed by the adapter before sampling the program menu
    QJsonObject managers;
    QStringList enabled; // preserve the organizer priority order in sameHost()
    programs::Sample menu;
    bool sameHost(const Layout& other) const;
};
struct Lease {
    QString id, source, runtime;
    bool vr() const { return runtime != "se"; }
    bool virtualVr() const { return runtime == "vr-virtual"; }
    QJsonObject identity(const Layout& host) const;
};

void require(bool ok, const QString& issue);
QString join(QString root, QString relative);
QString key(const QString& path);
bool below(const QString& item, const QString& directory);
QString digest(const QJsonValue& data);
QStringList sorted(const QSet<QString>& values);
QJsonObject parseObject(QByteArray bytes);
QByteArray readFile(const QString& path, int maxBytes = 8 << 20);
std::optional<QByteArray> optional(const QString& path, int maxBytes = 8 << 20);
QJsonObject document(const QString& path);
QString profilePath(const Layout& host, const QString& name);
QString dataPath(const Layout& host, const QString& mod, const QString& profile);
research::LocalFolder resultChild(const research::LocalFolder& parent, const QString& leaf, bool exclusive = false);
bool folder(const QString& directory);
quint32 linkCount(const QString& path);
void requireLink(const QString& link, const QString& target, const QString& mode);
struct Inventory {
    QJsonObject files;
    QStringList directories;
    qint64 bytes = 0;
    bool operator==(const Inventory&) const = default;
    QJsonObject evidence() const;
    QString fingerprint() const;
};
enum class Kind { Plain, Plugin, Game, Root };
Inventory scan(const QString& path, Kind kind, const QSet<QString>& bound = {});
QJsonObject pin(const QString& path);
QJsonObject orderFiles(const Layout& host, const QString& profile);
QStringList activeMods(QByteArrayView raw);
QStringList active(const Layout& host, const QString& profile);

struct Bindings {
    QMap<QString, QString> targets; // normalized root destination -> verified physical source
    QSet<QString> outputs;
    QJsonObject dna, watchdog;
};
Bindings integrations(const Layout& host, const Lease& lease, bool returning = false);
Bindings watchdogBindings(const Layout& host, const QString& source, bool returning = false);
QStringList watchdogNames(const Layout& host);
struct Proof {
    QJsonObject evidence;
    QString loader, cache;
    Inventory original;
    QJsonObject winners;
    bool passive = false;
    bool operator==(const Proof& other) const = default;
};
Proof inspect(const Layout& host, const Lease& lease);
void checkProviders(const Layout& host, const Lease& lease, const Proof& proof);
QSet<QString> returnBindings(const Layout& prepared, const Lease& lease, const Proof& proof);
void checkReturned(const Layout& prepared, const Lease& lease, const Proof& proof);
}
