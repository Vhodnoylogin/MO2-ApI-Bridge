#pragma once
#include "local_input.h"
#include <QJsonObject>

namespace bridge::runtime {
// The storage location is a property of the installed Bridge, never of an
// HTTP request, the current working directory or the selected profile.
QString pluginRoot();
research::LocalFolder storage(const QString& plugins, bool create, const QJsonObject& roots = {});
research::LocalFolder area(const QString& name);
void checkDestination(const QString& directory, const QString& plugins, const QJsonObject& roots);
}
