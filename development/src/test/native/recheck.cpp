// Park immediately after the first complete read. The test parent mutates
// only its private fixture before letting the second check continue.
#include "saved_profiles.h"
#include "profile_layers.h"
#include <iostream>
#include <stdexcept>

int wmain(int argc, wchar_t** argv) {
    if (argc != 2 && argc != 3) return 2;
    const auto report = research::exportSaved(QString::fromWCharArray(argv[1]), {});
    std::optional<research::PhysicalIndex> index;
    if (argc == 3) index.emplace(report);
    std::cout << "ready" << std::endl;
    if (std::cin.get() != 'x') return 3;
    try {
        if (index) index->recheck();
        else research::recheckSaved(report);
    } catch (const std::runtime_error&) {
        return 1;
    }
    return 0;
}
