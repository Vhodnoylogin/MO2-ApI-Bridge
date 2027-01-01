#pragma once
#include "catalog.h"
#include <QJsonArray>
#include <QJsonObject>
#include <QSet>

namespace MOBase { class IOrganizer; class IModList; class IPluginList; class IModInterface; }

namespace bridge::inventory {
using Fields = QSet<QString>;
extern const Fields modFields, pluginFields;
bool active(MOBase::IPluginList& list, const QString& name);
MOBase::IModInterface* requireMod(MOBase::IOrganizer& host, const QString& name, const Catalog& messages, bool exact = true);
QJsonArray pluginOrder(MOBase::IPluginList& list);
QJsonArray mods(MOBase::IModList& list, bool compact, const Fields& fields = modFields, const Fields& names = {},
                const Catalog& messages = {});
QJsonArray plugins(MOBase::IOrganizer& host, const Fields& fields = pluginFields, const Fields& names = {},
                   const Catalog& messages = {});
QJsonObject origins(MOBase::IOrganizer& host, const QString& path);
QJsonObject list(MOBase::IOrganizer& host, const QString& path, const QJsonObject& args, const Catalog& messages);
QJsonObject links(MOBase::IOrganizer& host, const QJsonObject& args, const Catalog& messages, bool diagnostics);
QJsonObject files(MOBase::IOrganizer& host, const QString& path, const QJsonObject& args, const Catalog& messages);
}
