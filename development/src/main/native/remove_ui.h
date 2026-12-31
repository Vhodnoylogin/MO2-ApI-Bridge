#pragma once
#include "local_input.h"
#include <QJsonObject>
#include <functional>

class QMainWindow;
namespace MOBase { class IOrganizer; }
namespace bridge::mods {
struct TargetFolder {
    QString name, path;
    research::DirectoryId id;
    void verify(MOBase::IOrganizer& host) const;
    static TargetFolder identify(MOBase::IOrganizer& host, const QString& name);
};
QJsonObject nativeRemove(MOBase::IOrganizer& host, QMainWindow* window, const TargetFolder& target,
                         const QJsonObject& config, const std::function<void()>& confirm);
}
