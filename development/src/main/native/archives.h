#pragma once
#include "binary.h"
#include "local_input.h"
#include <QHash>
#include <QSet>
#include <QJsonObject>

namespace research::compat {
struct Member {
    quint32 offset, size, version;
    bool compressed, embedded;
    QByteArray read(Bytes blob, qsizetype limit = 64 * 1024 * 1024) const;
};
struct Archive {
    QStringList keys;
    QHash<QString, Member> members;
    explicit Archive(Bytes blob);
};
bool supportedMember(const QString& path);
QStringList archiveLines(const QString& file, PinnedInputs& pins);
QStringList primaryOrder(const QString& game, const QString& profile, bool vr, PinnedInputs& pins);
struct Mounts {
    QStringList order;
    QJsonObject origins;
    Mounts(const QStringList& primary, const QSet<QString>& available, const QStringList& active,
           bool vr, const QSet<QString>& hints);
};
}
