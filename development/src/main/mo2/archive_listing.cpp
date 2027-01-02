#include "archive_scan.h"
#include "plugin_graph.h"
#include "request_values.h"
#include <algorithm>

namespace bridge::install {
Index listing(const archives::Inventory& entries) {
    Index result;
    for (const auto& file : entries) {
        if (file.directory) continue;
        const auto key = file.path.toLower();
        if (("/" + key).endsWith("/fomod/moduleconfig.xml")) {
            if (file.size > fomod::ConfigLimit || result.configs.size() >= 8)
                input::invalid("Archive ModuleConfig limit");
            result.configs.append(file.path);
        }
        result.members.insert(key,file.path);
        result.sizes.insert(key,file.size);
    }
    std::sort(result.configs.begin(),result.configs.end(),unicodeLess);
    return result;
}
}
