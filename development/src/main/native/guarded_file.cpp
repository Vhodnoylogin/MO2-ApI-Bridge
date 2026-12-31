#include "guarded_file.h"
#include "text.h"
#include <QScopeGuard>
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

void discardEmpty(const QString& path, research::DirectoryId expected) {
    const research::LocalFolder folder(parent(path));
    ensure(folder.exists() && research::childPath(folder.path(), path.section('\\', -1)) == path,
           "Invalid directory");
    const auto h = CreateFileW(reinterpret_cast<LPCWSTR>(("\\\\?\\" + path).utf16()), DELETE | FILE_READ_ATTRIBUTES,
        FILE_SHARE_READ | FILE_SHARE_WRITE, nullptr, OPEN_EXISTING,
        FILE_FLAG_BACKUP_SEMANTICS | FILE_FLAG_OPEN_REPARSE_POINT, nullptr);
    ensure(h != INVALID_HANDLE_VALUE, "Cannot claim new directory");
    auto close = qScopeGuard([h] { CloseHandle(h); });
    BY_HANDLE_FILE_INFORMATION info{};
    ensure(GetFileInformationByHandle(h, &info) && (info.dwFileAttributes & FILE_ATTRIBUTE_DIRECTORY) &&
           !(info.dwFileAttributes & FILE_ATTRIBUTE_REPARSE_POINT) && info.dwVolumeSerialNumber == expected.volume &&
           (quint64(info.nFileIndexHigh) << 32 | info.nFileIndexLow) == expected.file, "Directory replaced");
    FILE_DISPOSITION_INFO dispose{TRUE};
    ensure(SetFileInformationByHandle(h, FileDispositionInfo, &dispose, sizeof dispose),
           "Cannot remove directory. Check for new files");
}

static void move(void* entry, const QString& path) {
    const auto size = path.size() * sizeof(wchar_t);
    QByteArray buffer(sizeof(FILE_RENAME_INFO) + size, 0);
    auto& info = *reinterpret_cast<FILE_RENAME_INFO*>(buffer.data());
    info.FileNameLength = DWORD(size);
    std::memcpy(info.FileName, path.utf16(), size);
    ensure(SetFileInformationByHandle(entry, FileRenameInfo, &info, DWORD(buffer.size())),
           "Cannot move verified file");
}

void Guard::replace(const QByteArray& replacement) {
    // No overwrites. In a name collision keep the old data under its
    // recovery name if even the conditional rollback becomes impossible.
    const auto target = research::childPath(directory.path(), name);
    const auto receipt = research::childPath(directory.path(),
        ".bridge-previous-" + QUuid::createUuid().toString(QUuid::Id128));
    const auto source = research::childPath(directory.path(),
        ".bridge-write-" + QUuid::createUuid().toString(QUuid::Id128));
    auto h = CreateFileW(reinterpret_cast<LPCWSTR>(("\\\\?\\" + source).utf16()), DELETE | GENERIC_WRITE,
                         FILE_SHARE_READ, nullptr, CREATE_NEW, FILE_ATTRIBUTE_NORMAL, nullptr);
    ensure(h != INVALID_HANDLE_VALUE, "Cannot stage replacement");
    bool published = false;
    auto cleanup = qScopeGuard([&] {
        if (!published) {
            FILE_DISPOSITION_INFO dispose{TRUE};
            SetFileInformationByHandle(h, FileDispositionInfo, &dispose, sizeof dispose);
        }
        CloseHandle(h);
    });
    DWORD n = 0;
    ensure(replacement.size() <= UINT32_MAX && WriteFile(h, replacement.constData(), DWORD(replacement.size()), &n, nullptr) &&
           n == replacement.size() && FlushFileBuffers(h) &&
           research::verifiedDigest(source, stamp(source), QDeadlineTimer(30000)) == research::sha256(replacement),
           "Could not verify staged bytes");
    move(handle.get(), receipt);
    try {
        move(h, target);
        published = true;
    } catch (...) {
        move(handle.get(), target);
        throw;
    }
    discard();
}
}
