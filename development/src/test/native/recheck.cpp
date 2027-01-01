// Park immediately after the first complete read. The test parent mutates
// only its private fixture before letting the second check continue.
#include "saved_profiles.h"
#include "profile_layers.h"
#include "crc32.h"
#include <iostream>
#include <stdexcept>

int wmain(int argc, wchar_t** argv) {
    if (argc != 2 && argc != 3) return 2;
    const auto report = research::exportSaved(QString::fromWCharArray(argv[1]), {});
    std::optional<research::PhysicalIndex> index;
    research::PinnedInputs pins;
    if (argc == 3 && QString::fromWCharArray(argv[2]) == "index") index.emplace(report);
    else if (argc == 3) {
        const auto path = research::childPath(report.value("paths").toObject().value("downloads").toString(),
                                              "archive.zip");
        quint32 crc = 0;
        const auto digest = pins.digest(path, 1024 * 1024, &crc);
        if (digest.isEmpty() || crc != bridge::crc32(research::readRequired(path)) ||
            bridge::crc32("123456789") != 0xcbf43926u) return 4;
        pins.read(path + ".meta", 1024);
    }
    std::cout << "ready" << std::endl;
    if (std::cin.get() != 'x') return 3;
    try {
        pins.recheck();
        if (index) index->recheck();
        else research::recheckSaved(report);
    } catch (const std::runtime_error&) {
        return 1;
    }
    return 0;
}
