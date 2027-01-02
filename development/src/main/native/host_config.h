#pragma once
#include "session.h"

namespace bridge {
inline constexpr auto PluginName = "MO2 ApI Bridge";
inline constexpr auto NativeVersion = "3.0.1";
inline constexpr auto AnalysisAction = "mo2aibridge-research";

QString modulePath();
QString dataDirectory();
QString profilesIdentity(const QString& path);
Catalog hostCatalog(QString language = "auto");
int configuredPort();
struct HostConfig {
    SessionOptions options;
    http::Limits limits;
    int port, attempts, verifyMs;
    qint64 verifyBytes;
    bool researchAccess;
    QJsonObject values;
    explicit HostConfig(Catalog messages, const QJsonObject& roots = {});
};

// A published file is revoked only while it still contains this boot's key.
class Credential final {
    QString path;
    QByteArray contents;
public:
    Credential() = default;
    ~Credential() { clear(); }
    Q_DISABLE_COPY_MOVE(Credential)
    static QByteArray generate();
    QString publish(const QString& directory, quint16 port, int wanted, const QByteArray& token);
    void clear() noexcept;
    QString location() const { return path; }
};
}
