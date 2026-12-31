#pragma once
#include "local_input.h"

namespace bridge::files {
// Use only for entries a caller has already proved belong to this operation.
// Hold the directory and the original entry while checking bytes and identity.
// Never use a path-based fallback after a denied lock or failed rename.
class Guard final {
    research::LocalFolder directory;
    QString name;
    std::shared_ptr<void> handle;
public:
    Guard(const QString& path, const research::FileStamp& expected, const QString& sha256);
    Guard(const Guard&) = delete;
    Guard& operator=(const Guard&) = delete;
    void discard();
    void replace(const QByteArray& replacement);
};
research::FileStamp stamp(const QString& path);
void discardEmpty(const QString& path, research::DirectoryId expected);
}
