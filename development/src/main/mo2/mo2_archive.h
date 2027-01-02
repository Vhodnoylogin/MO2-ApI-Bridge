#pragma once
#include "archives/archive_reader.h"
#include <memory>

namespace bridge::install {
// The MO2 wrapper supplies selection and extraction. Read the additional
// metadata it omits through the same installation's 7-Zip handler first.
archives::Inventory inspectProperties(const QString& path, const QDeadlineTimer& deadline);
std::unique_ptr<archives::Reader> openArchive(const QString& path, const QDeadlineTimer& deadline);
}
