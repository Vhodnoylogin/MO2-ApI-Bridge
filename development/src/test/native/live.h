#pragma once
#include <imoinfo.h>

// Test-only hooks. Not part of either distributable.
namespace live {
inline bool requested() {
    return !qEnvironmentVariableIsEmpty("MO2_BRIDGE_PROBE_ROOT");
}
void exercise(MOBase::IOrganizer& organizer, QMainWindow* window);
void research(MOBase::IOrganizer& organizer, QWidget* window);
}
