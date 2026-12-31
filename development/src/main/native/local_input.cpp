#include "local_input.h"
#include <Windows.h>
#include <memory>
#include <stdexcept>
#include <vector>

namespace research {
namespace {
[[noreturn]] void fail(const QString& what, const QString& path) {
    throw std::runtime_error((what + ": " + path).toStdString());
}

struct Close {
    void operator()(void* h) const { CloseHandle(h); }
};
struct CloseSearch {
    void operator()(void* h) const { FindClose(h); }
};
using Handle = std::unique_ptr<void, Close>;
using Search = std::unique_ptr<void, CloseSearch>;

bool simple(QStringView part) {
    if (part.isEmpty() || part.endsWith('.') || part.endsWith(' ')) return false;
    for (const auto c : part)
        if (c.unicode() < 32 || QStringView(u"<>:\"/\\|?*").contains(c)) return false;
    return true;
}

void checkDrive(const QString& path) {
    if (path.size() < 3 || !QStringView(u"ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz").contains(path[0])
        || path[1] != ':' || path[2] != '\\') fail("Expected a local absolute path", path);
    const auto type = GetDriveTypeW(path.left(3).toStdWString().c_str());
    if (type != DRIVE_FIXED && type != DRIVE_REMOVABLE && type != DRIVE_RAMDISK)
        fail("Expected a local drive", path);
}

std::wstring extended(const QString& path) {
    return (QStringLiteral("\\\\?\\") + path).toStdWString();
}

// Hold ancestors against rename while opening descendants. Never traverse a
// junction or symlink, even if the final target is on the same volume.
class Folder {
    std::vector<Handle> chain;
public:
    bool exists = true;
    QString path;
    explicit Folder(const QString& dir) {
        checkDrive(dir);
        path = dir.left(3);
        for (const auto& part : dir.mid(3).split('\\', Qt::SkipEmptyParts)) {
            path = childPath(path, part);
            if (!exists) continue;
            const auto h = CreateFileW(extended(path).c_str(), FILE_READ_ATTRIBUTES,
                FILE_SHARE_READ | FILE_SHARE_WRITE, nullptr, OPEN_EXISTING,
                FILE_FLAG_BACKUP_SEMANTICS | FILE_FLAG_OPEN_REPARSE_POINT, nullptr);
            if (h == INVALID_HANDLE_VALUE) {
                const auto error = GetLastError();
                if (error != ERROR_FILE_NOT_FOUND && error != ERROR_PATH_NOT_FOUND)
                    fail("Cannot access directory", path);
                exists = false;
                continue;
            }
            Handle guard(h);
            BY_HANDLE_FILE_INFORMATION info{};
            if (!GetFileInformationByHandle(h, &info) ||
                !(info.dwFileAttributes & FILE_ATTRIBUTE_DIRECTORY) ||
                (info.dwFileAttributes & FILE_ATTRIBUTE_REPARSE_POINT))
                fail("Redirected or invalid directory", path);
            chain.emplace_back(std::move(guard));
        }
    }
};

qint64 timestamp(FILETIME t) {
    return static_cast<qint64>((quint64(t.dwHighDateTime) << 32) | t.dwLowDateTime);
}
quint64 length(DWORD high, DWORD low) {
    return (quint64(high) << 32) | low;
}
BY_HANDLE_FILE_INFORMATION metadata(HANDLE h, const QString& path) {
    BY_HANDLE_FILE_INFORMATION info{};
    if (!GetFileInformationByHandle(h, &info) || GetFileType(h) != FILE_TYPE_DISK ||
        (info.dwFileAttributes & (FILE_ATTRIBUTE_DIRECTORY | FILE_ATTRIBUTE_REPARSE_POINT)))
        fail("Expected an ordinary local file", path);
    return info;
}
}

QString childPath(const QString& directory, const QString& filename) {
    if (!simple(filename)) fail("Invalid path component", filename);
    return directory + (directory.endsWith('\\') ? "" : "\\") + filename;
}

QString localPath(QString raw, const QString& base) {
    raw.replace('/', '\\');
    if (raw.startsWith('\\') || raw.isEmpty()) fail("Expected a local path", raw);
    if (!base.isEmpty() && !raw.contains(':')) raw = base + "\\" + raw;
    checkDrive(raw);
    QString result = raw.left(3);
    for (const auto& part : raw.mid(3).split('\\', Qt::SkipEmptyParts)) {
        if (part != ".") result = childPath(result, part);
    }
    return Folder(result).path;
}

QList<DirectoryEntry> children(const QString& directory) {
    Folder folder(directory);
    if (!folder.exists) fail("Missing directory", directory);
    WIN32_FIND_DATAW data{};
    const auto pattern = extended(directory + (directory.endsWith('\\') ? "*" : "\\*"));
    const auto first = FindFirstFileExW(pattern.c_str(), FindExInfoBasic, &data,
                                        FindExSearchNameMatch, nullptr, FIND_FIRST_EX_LARGE_FETCH);
    if (first == INVALID_HANDLE_VALUE) {
        if (GetLastError() == ERROR_FILE_NOT_FOUND) return {};
        fail("Could not enumerate directory", directory);
    }
    Search guard(first);
    QList<DirectoryEntry> entries;
    do {
        auto name = QString::fromWCharArray(data.cFileName);
        if (name == "." || name == "..") continue;
        entries.append(DirectoryEntry{std::move(name),
            bool(data.dwFileAttributes & FILE_ATTRIBUTE_REPARSE_POINT),
            bool(data.dwFileAttributes & FILE_ATTRIBUTE_DIRECTORY),
            static_cast<qint64>(length(data.nFileSizeHigh, data.nFileSizeLow)),
            timestamp(data.ftLastWriteTime)});
    } while (FindNextFileW(first, &data));
    if (GetLastError() != ERROR_NO_MORE_FILES) fail("Incomplete directory enumeration", directory);
    return entries;
}

std::optional<QByteArray> readOptional(const QString& path, int limit) {
    const auto split = path.lastIndexOf('\\');
    if (split < 2 || !simple(QStringView(path).mid(split + 1)) || limit < 0)
        fail("Invalid file input", path);
    Folder parent(path.left(qMax<qsizetype>(split, 3)));
    if (!parent.exists) return std::nullopt;
    const auto h = CreateFileW(extended(path).c_str(), GENERIC_READ,
        FILE_SHARE_READ | FILE_SHARE_WRITE | FILE_SHARE_DELETE, nullptr, OPEN_EXISTING,
        FILE_FLAG_OPEN_REPARSE_POINT | FILE_FLAG_SEQUENTIAL_SCAN, nullptr);
    if (h == INVALID_HANDLE_VALUE) {
        if (GetLastError() == ERROR_FILE_NOT_FOUND) return std::nullopt;
        fail("Could not open input", path);
    }
    Handle guard(h);
    const auto before = metadata(h, path);
    const auto size = length(before.nFileSizeHigh, before.nFileSizeLow);
    if (size > static_cast<quint64>(limit)) fail("Input exceeds byte limit", path);
    QByteArray raw(static_cast<qsizetype>(size), Qt::Uninitialized);
    DWORD received = 0;
    if (size && (!ReadFile(h, raw.data(), static_cast<DWORD>(size), &received, nullptr) ||
                 received != size)) fail("Incomplete input", path);
    const auto after = metadata(h, path);
    if (size != length(after.nFileSizeHigh, after.nFileSizeLow) ||
        timestamp(before.ftLastWriteTime) != timestamp(after.ftLastWriteTime))
        fail("Input changed during read", path);
    return raw;
}

QByteArray readRequired(const QString& path, int limit) {
    auto input = readOptional(path, limit);
    if (!input) fail("Expected a regular file", path);
    return std::move(*input);
}
}
