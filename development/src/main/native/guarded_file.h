#pragma once
#include "local_input.h"

namespace bridge::files {
// The caller holds the destination directory and any source read locks.
// Entries are reserved with CREATE_NEW. Before commit, rollback follows
// the original handle even if publication succeeds for only part of a set.
class PendingFile final {
    void* handle = nullptr;
    bool committed = false;
    void create(const QString& path);
public:
    PendingFile() = default;
    PendingFile(const PendingFile&) = delete;
    PendingFile& operator=(const PendingFile&) = delete;
    ~PendingFile();
    void copy(const QString& from, const QString& to, const research::FileStamp& stamp);
    void write(const QString& to, const QByteArray& content);
    void publish(const QString& path);
    void commit() noexcept { committed = true; }
};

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
    void moveTo(const QString& destination);
    research::DirectoryId replace(const QByteArray& replacement);
};
research::FileStamp stamp(const QString& path);
void discardEmpty(const QString& path, research::DirectoryId expected);
void moveDirectory(const QString& path, research::DirectoryId expected, const QString& destination);
}
