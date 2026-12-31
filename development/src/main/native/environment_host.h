#pragma once
#include "managed_profile.h"

namespace bridge {
class OrganizerRead;
class HostSignals;
}

namespace bridge::environment {
Layout capture(MOBase::IOrganizer& host, QMainWindow* window, const QString& instance, const QString& boot);
bool available(MOBase::IOrganizer& host, QMainWindow* window, HostSignals& hooks);
struct PassiveSettings {
    QMap<QString, QVariant> changed;
    void suspend(MOBase::IOrganizer& host, const Layout& layout);
    void restore(MOBase::IOrganizer& host);
};
struct Options {
    Lease lease;
    QString target;
    QJsonObject order;
    QJsonArray pins;
    std::optional<SaveSpec> fixture;
};
Options parse(const Change& change, int capacity);
QJsonObject observe(OrganizerRead& reader);
QFuture<QJsonObject> vfs(OrganizerRead& reader, const Layout& host, const QJsonArray& pins,
                         qint64 budget, int timeout, const Change* writer);
}
