#pragma once
#include "environment_input.h"
#include "guarded_file.h"
#include <vector>

namespace bridge::environment {
// Captured before returning the launch receipt. No ownership is inferred
// from a later scan of the game folder.
struct Deployment {
    struct Member {
        QString relative, hash;
        research::FileStamp stamp;
    };
    QString journal, sha;
    research::FileStamp identity{};
    QMap<QString, Member> copies;
    QMap<QString, research::DirectoryId> created;
};
Deployment captureDeployment(const Layout& host, const Proof& proof);

// Acquire all handles and audit the whole plan off the UI thread. Perform
// only the conditional changes when the host confirms it is still idle.
class ReturnPlan {
    struct Entry {
        std::unique_ptr<files::Guard> guard;
        std::optional<QByteArray> stock;
    };
    std::vector<Entry> entries;
    QMap<QString, research::DirectoryId> created;
    std::unique_ptr<files::Guard> journal;
public:
    ReturnPlan(const Layout& host, const Lease& lease, const Proof& proof, const Deployment& receipt);
    void commit();
};
}
