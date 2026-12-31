#pragma once
#include "local_input.h"

namespace bridge::files {
// Use only for entries a caller has already proved belong to this operation.
// Hold both the directory and entry. Temporary MO2 documents can change
// during normal use. After switching away we pin their final identities and
// claim every entry before discarding even one.
class OwnedFile {
protected:
    research::LocalFolder directory;
    QString name;
    std::shared_ptr<void> handle;
public:
    OwnedFile(const QString& path, const research::FileStamp& expected);
    OwnedFile(const OwnedFile&) = delete;
    OwnedFile& operator=(const OwnedFile&) = delete;
    void discard();
};

// A save, deployed file or replacement always requires the expected bytes.
class Guard final : public OwnedFile {
public:
    Guard(const QString& path, const research::FileStamp& expected, const QString& sha256);
    void replace(const QByteArray& replacement);
};
research::FileStamp stamp(const QString& path);
void discardEmpty(const QString& path, research::DirectoryId expected);
}
