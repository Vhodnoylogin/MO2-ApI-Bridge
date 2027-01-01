#pragma once
#include "host_config.h"
#include <versioninfo.h>
#include <QFileInfo>

namespace bridge {
// One product version for the three MO2 entries, /session and both packages.
// UIBase's regular version type expects the numeric part of a preview tag.
inline MOBase::VersionInfo moduleVersion() {
    return MOBase::VersionInfo(QString::fromLatin1(NativeVersion).section('-',0,0),
                               MOBase::VersionInfo::SCHEME_REGULAR);
}

inline bool nativeLayout(const QString& directory) {
    const QFileInfo root(directory);
    return root.isDir() && !root.isSymLink() && !root.isJunction() &&
        !QFileInfo::exists(directory + "/__init__.py") &&
        !QFileInfo::exists(directory + "/__init__.pyc") &&
        !QFileInfo::exists(directory + ".py");
}
}
