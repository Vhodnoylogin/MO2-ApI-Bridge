#pragma once
#include <QJsonObject>
#include <QDir>

namespace bridge::install {
inline constexpr auto InstallerName = "MO2 ApI Bridge Native Installer";
inline constexpr auto EndpointName = "mo2aibridge.selected-install.v1";

inline bool samePath(const QString& a, const QString& b) {
    if (a.isEmpty() || b.isEmpty()) return false;
    return !QDir::cleanPath(QDir::fromNativeSeparators(a)).compare(
        QDir::cleanPath(QDir::fromNativeSeparators(b)),Qt::CaseInsensitive);
}

template<class Host>
QJsonObject roots(Host& host) {
    return {{"profile",host.profileName()},{"profilePath",host.profilePath()},
            {"mods",host.modsPath()},{"downloads",host.downloadsPath()}};
}
}
