#include "guarded_file.h"
#include "text.h"
#include <QFile>
#include <cstring>
#include <QUuid>
#include <stdexcept>
#include <windows.h>

namespace bridge::files {
namespace {
void ensure(bool ok, const char* message) { if (!ok) throw std::runtime_error(message); }
QString parent(const QString& path) {
    const auto cut = path.lastIndexOf('\\');
    ensure(cut >= 2, "Not a local file");
    return path.left(qMax<qsizetype>(cut, 3));
}
}
research::FileStamp stamp(const QString& path) {
    return research::LocalFolder(parent(path)).stamp(path.section('\\', -1));
}

OwnedFile::OwnedFile(const QString& path, const research::FileStamp& expected)
    : directory(parent(path)), name(path.section('\\', -1)) {
    ensure(expected.regular && directory.exists() && research::childPath(directory.path(), name) == path,
           "Invalid file to change");
    auto h = CreateFileW(reinterpret_cast<LPCWSTR>(("\\\\?\\" + path).utf16()), DELETE | GENERIC_READ,
                         FILE_SHARE_READ, nullptr, OPEN_EXISTING, FILE_FLAG_OPEN_REPARSE_POINT, nullptr);
    ensure(h != INVALID_HANDLE_VALUE, "Cannot lock file for change");
    handle.reset(h, CloseHandle);
    BY_HANDLE_FILE_INFORMATION info{};
    ensure(GetFileInformationByHandle(h, &info) && GetFileType(h) == FILE_TYPE_DISK && info.nNumberOfLinks == 1 &&
           !(info.dwFileAttributes & (FILE_ATTRIBUTE_DIRECTORY | FILE_ATTRIBUTE_REPARSE_POINT | FILE_ATTRIBUTE_READONLY)) &&
           directory.stamp(name) == expected, "File changed or unsafe to claim");
}

Guard::Guard(const QString& path, const research::FileStamp& expected, const QString& sha256)
    : OwnedFile(path, expected) {
    ensure(research::verifiedDigest(path, expected, QDeadlineTimer(30000)) == sha256, "File contents changed");
}

void OwnedFile::discard() {
    FILE_DISPOSITION_INFO dispose{TRUE};
    ensure(handle && SetFileInformationByHandle(handle.get(), FileDispositionInfo, &dispose, sizeof dispose),
           "Cannot remove verified file");
    handle.reset();
}

static std::shared_ptr<void> claimDirectory(const QString& path, research::DirectoryId expected) {
    const research::LocalFolder folder(parent(path));
    ensure(folder.exists() && research::childPath(folder.path(), path.section('\\', -1)) == path,
           "Invalid directory");
    const auto h = CreateFileW(reinterpret_cast<LPCWSTR>(("\\\\?\\" + path).utf16()), DELETE | FILE_READ_ATTRIBUTES,
        FILE_SHARE_READ | FILE_SHARE_WRITE, nullptr, OPEN_EXISTING,
        FILE_FLAG_BACKUP_SEMANTICS | FILE_FLAG_OPEN_REPARSE_POINT, nullptr);
    ensure(h != INVALID_HANDLE_VALUE, "Cannot claim new directory");
    std::shared_ptr<void> owner(h, CloseHandle);
    BY_HANDLE_FILE_INFORMATION info{};
    ensure(GetFileInformationByHandle(h, &info) && (info.dwFileAttributes & FILE_ATTRIBUTE_DIRECTORY) &&
           !(info.dwFileAttributes & FILE_ATTRIBUTE_REPARSE_POINT) && info.dwVolumeSerialNumber == expected.volume &&
           (quint64(info.nFileIndexHigh) << 32 | info.nFileIndexLow) == expected.file, "Directory replaced");
    return owner;
}

void discardEmpty(const QString& path, research::DirectoryId expected) {
    const auto entry = claimDirectory(path, expected);
    FILE_DISPOSITION_INFO dispose{TRUE};
    ensure(SetFileInformationByHandle(entry.get(), FileDispositionInfo, &dispose, sizeof dispose),
           "Cannot remove directory. Check for new files");
}

static void move(void* entry, const QString& destination) {
    const QString path = "\\\\?\\" + destination;
    const auto size = path.size() * sizeof(wchar_t);
    QByteArray buffer(sizeof(FILE_RENAME_INFO) + size, 0);
    auto& info = *reinterpret_cast<FILE_RENAME_INFO*>(buffer.data());
    info.FileNameLength = DWORD(size);
    std::memcpy(info.FileName, path.utf16(), size);
    if (!SetFileInformationByHandle(entry, FileRenameInfo, &info, DWORD(buffer.size()))) {
        const auto code = GetLastError();
        throw std::runtime_error("Cannot move verified entry, Windows error " + std::to_string(code));
    }
}

void moveDirectory(const QString& path, research::DirectoryId expected, const QString& destination) {
    const research::LocalFolder from(parent(path)), to(parent(destination));
    ensure(from.exists() && to.exists() && to.id().volume == expected.volume &&
           research::childPath(to.path(), destination.section('\\', -1)) == destination,
           "Invalid result directory");
    const auto entry = claimDirectory(path, expected);
    move(entry.get(), destination); // no replacement, no copy-and-delete fallback
}

PendingFile::~PendingFile() {
    if (!handle) return;
    if (!committed) {
        FILE_DISPOSITION_INFO drop{TRUE};
        SetFileInformationByHandle(handle, FileDispositionInfo, &drop, sizeof drop);
    }
    CloseHandle(handle);
}

void PendingFile::create(const QString& path) {
    ensure(!handle, "Temporary file already open");
    auto h = CreateFileW(reinterpret_cast<LPCWSTR>(("\\\\?\\" + path).utf16()), DELETE | GENERIC_WRITE,
                         FILE_SHARE_READ, nullptr, CREATE_NEW, FILE_ATTRIBUTE_NORMAL, nullptr);
    ensure(h != INVALID_HANDLE_VALUE, "Cannot reserve a new file");
    handle = h;
}

void PendingFile::copy(const QString& from, const QString& to, const research::FileStamp& stamp) {
    QFile input(from);
    ensure(stamp.regular && input.open(QIODevice::ReadOnly) && input.size() == stamp.size, "Cannot read source");
    create(to);
    QDeadlineTimer deadline(30000);
    QByteArray buffer(256 * 1024, Qt::Uninitialized);
    for (qint64 remaining = stamp.size; remaining > 0;) {
        const auto count = DWORD(qMin<qint64>(remaining, buffer.size()));
        DWORD written = 0;
        ensure(!deadline.hasExpired() && input.read(buffer.data(), count) == count &&
               WriteFile(handle, buffer.constData(), count, &written, nullptr) && count == written,
               "Incomplete file copy");
        remaining -= count;
    }
    const FILETIME modified{DWORD(stamp.modified), DWORD(quint64(stamp.modified) >> 32)};
    ensure(FlushFileBuffers(handle) && SetFileTime(handle, nullptr, nullptr, &modified),
           "Cannot finish file copy");
}

void PendingFile::write(const QString& to, const QByteArray& content) {
    create(to);
    DWORD n = 0;
    ensure(content.size() <= UINT32_MAX && WriteFile(handle, content.constData(), DWORD(content.size()), &n, nullptr) &&
           n == content.size() && FlushFileBuffers(handle) &&
           research::verifiedDigest(to, stamp(to), QDeadlineTimer(30000)) == research::sha256(content),
           "Could not verify staged bytes");
}

void PendingFile::publish(const QString& path) {
    ensure(handle && !committed, "Temporary file not available");
    move(handle, path);
}

void Guard::moveTo(const QString& destination) {
    research::LocalFolder next(parent(destination));
    auto leaf = destination.section('\\', -1);
    ensure(handle && next.exists() && next.id().volume == directory.id().volume &&
           research::childPath(next.path(), leaf) == destination, "Invalid guarded move");
    move(handle.get(), destination); // Same object, no replacement, keep the claim.
    directory = std::move(next);
    name = std::move(leaf);
}

research::DirectoryId Guard::replace(const QByteArray& replacement) {
    // No overwrites. In a name collision keep the old data under its
    // recovery name if even the conditional rollback becomes impossible.
    const auto target = research::childPath(directory.path(), name);
    const auto receipt = research::childPath(directory.path(),
        ".bridge-previous-" + QUuid::createUuid().toString(QUuid::Id128));
    const auto source = research::childPath(directory.path(),
        ".bridge-write-" + QUuid::createUuid().toString(QUuid::Id128));
    PendingFile pending;
    pending.write(source, replacement);
    const auto id = stamp(source).id; // still exclusively held by pending
    move(handle.get(), receipt);
    try {
        pending.publish(target);
        pending.commit();
    } catch (...) {
        move(handle.get(), target);
        throw;
    }
    discard();
    return id;
}
}
