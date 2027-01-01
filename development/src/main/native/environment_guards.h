#pragma once
#include "environment_input.h"

namespace bridge::environment {
class OwnedSaves;

// Hold the user's files for the lifetime of the lease. The public receipt
// contains aggregate evidence only. No file bytes or paths are exported.
class OriginalInputs final {
    struct State;
    std::unique_ptr<State> state;
public:
    OriginalInputs(const Layout& layout, const Lease& lease, bool configs, const QString& documents);
    ~OriginalInputs();
    void verify(const OwnedSaves* owned, bool finalRead = false) const;
    void checkProbe(const OwnedSaves& owned) const;
    void describe(QJsonObject& evidence, bool restored, bool mapping) const;
    void release();
};
}
