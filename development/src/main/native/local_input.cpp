#include "local_input.h"
#include "crc32.h"
#include "text.h"
#include <QCryptographicHash>
#include <Windows.h>
#include <memory>
#include <stdexcept>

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
FileStamp fileStamp(HANDLE h, const BY_HANDLE_FILE_INFORMATION& info) {
    return {{info.dwVolumeSerialNumber, length(info.nFileIndexHigh, info.nFileIndexLow)},
            static_cast<qint64>(length(info.nFileSizeHigh, info.nFileSizeLow)), timestamp(info.ftLastWriteTime),
            timestamp(info.ftCreationTime), GetFileType(h) == FILE_TYPE_DISK &&
                !(info.dwFileAttributes & (FILE_ATTRIBUTE_DIRECTORY | FILE_ATTRIBUTE_REPARSE_POINT))};
}
}

struct LocalFolder::Node {
    std::shared_ptr<const Node> parent;
    Handle handle;
    DirectoryId identity;
};

LocalFolder::LocalFolder(const QString& path) {
    checkDrive(path);
    directory = path.left(3);
    descend({});
    for (const auto& part : path.mid(3).split('\\', Qt::SkipEmptyParts)) descend(part);
}

LocalFolder::LocalFolder(const LocalFolder& parent, const QString& name)
    : current(parent.current), directory(parent.directory) {
    if (name.isEmpty()) fail("Empty directory entry", directory);
    descend(name);
}

LocalFolder LocalFolder::child(const QString& name) const { return LocalFolder(*this, name); }

void LocalFolder::descend(const QString& name) {
    if (!name.isEmpty()) {
        directory = childPath(directory, name);
        if (!exists()) return;
    }
    const auto h = CreateFileW(extended(directory).c_str(), FILE_READ_ATTRIBUTES,
        FILE_SHARE_READ | FILE_SHARE_WRITE, nullptr, OPEN_EXISTING,
        FILE_FLAG_BACKUP_SEMANTICS | FILE_FLAG_OPEN_REPARSE_POINT, nullptr);
    if (h == INVALID_HANDLE_VALUE) {
        const auto error = GetLastError();
        if (error != ERROR_FILE_NOT_FOUND && error != ERROR_PATH_NOT_FOUND)
            fail("Cannot access directory", directory);
        current.reset();
        return;
    }
    Handle guard(h);
    BY_HANDLE_FILE_INFORMATION info{};
    if (!GetFileInformationByHandle(h, &info) ||
        !(info.dwFileAttributes & FILE_ATTRIBUTE_DIRECTORY) ||
        (info.dwFileAttributes & FILE_ATTRIBUTE_REPARSE_POINT))
        fail("Redirected or invalid directory", directory);
    current = std::make_shared<Node>(Node{current, std::move(guard),
        {info.dwVolumeSerialNumber, length(info.nFileIndexHigh, info.nFileIndexLow)}});
}

DirectoryId LocalFolder::id() const {
    if (!exists() || !current->identity.file) fail("Missing directory identity", directory);
    return current->identity;
}

bool validPart(QStringView name) {
    if (!simple(name)) return false;
    const auto dot = name.indexOf('.');
    const auto stem = name.left(dot < 0 ? name.size() : dot).toString().toUpper();
    if (stem == "CON" || stem == "PRN" || stem == "AUX" || stem == "NUL") return false;
    return !(stem.size() == 4 && (stem.startsWith("COM") || stem.startsWith("LPT"))
             && stem[3] >= '1' && stem[3] <= '9');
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
    return LocalFolder(result).path();
}

QList<DirectoryEntry> children(const QString& directory) {
    return LocalFolder(directory).entries();
}

QList<DirectoryEntry> LocalFolder::entries() const {
    if (!exists()) fail("Missing directory", directory);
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

FileStamp LocalFolder::stamp(const QString& name) const {
    if (!exists()) fail("Missing directory", directory);
    const auto path = childPath(directory, name);
    const auto h = CreateFileW(extended(path).c_str(), FILE_READ_ATTRIBUTES,
        FILE_SHARE_READ | FILE_SHARE_WRITE | FILE_SHARE_DELETE, nullptr, OPEN_EXISTING,
        FILE_FLAG_OPEN_REPARSE_POINT | FILE_FLAG_BACKUP_SEMANTICS, nullptr);
    if (h == INVALID_HANDLE_VALUE) fail("Cannot inspect file identity", path);
    Handle guard(h);
    BY_HANDLE_FILE_INFORMATION info{};
    if (!GetFileInformationByHandle(h, &info)) fail("Cannot inspect file identity", path);
    return fileStamp(h, info);
}

namespace {
std::optional<QByteArray> readLocalFile(const QString& path, qint64 limit, QCryptographicHash* hash,
                                        const FileStamp* expected = nullptr, const QDeadlineTimer* deadline = nullptr,
                                        quint32* crc = nullptr) {
    const auto split = path.lastIndexOf('\\');
    if (split < 2 || !simple(QStringView(path).mid(split + 1)) || limit < 0)
        fail("Invalid file input", path);
    LocalFolder parent(path.left(qMax<qsizetype>(split, 3)));
    if (!parent.exists()) return std::nullopt;
    const auto h = CreateFileW(extended(path).c_str(), GENERIC_READ,
        FILE_SHARE_READ | FILE_SHARE_WRITE | FILE_SHARE_DELETE, nullptr, OPEN_EXISTING,
        FILE_FLAG_OPEN_REPARSE_POINT | FILE_FLAG_SEQUENTIAL_SCAN, nullptr);
    if (h == INVALID_HANDLE_VALUE) {
        if (GetLastError() == ERROR_FILE_NOT_FOUND) return std::nullopt;
        fail("Could not open input", path);
    }
    Handle guard(h);
    const auto before = metadata(h, path);
    if (expected && fileStamp(h, before) != *expected) fail("Input changed before read", path);
    const auto size = length(before.nFileSizeHigh, before.nFileSizeLow);
    if (size > static_cast<quint64>(limit)) fail("Input exceeds byte limit", path);
    constexpr quint64 chunk = 256 * 1024;
    QByteArray raw(static_cast<qsizetype>(hash ? qMin(chunk, size) : size), Qt::Uninitialized);
    for (quint64 offset = 0; offset < size;) {
        if (deadline && deadline->hasExpired()) fail("Input time limit", path);
        const auto take = static_cast<DWORD>(qMin(chunk, size - offset));
        DWORD received = 0;
        char* where = raw.data() + (hash ? 0 : offset);
        if (!ReadFile(h, where, take, &received, nullptr) || received != take) fail("Incomplete input", path);
        if (hash) hash->addData(QByteArrayView(where, received));
        if (crc) *crc = bridge::crc32(QByteArrayView(where, received), *crc);
        offset += received;
    }
    const auto after = metadata(h, path);
    if (fileStamp(h, before) != fileStamp(h, after))
        fail("Input changed during read", path);
    return hash ? QByteArray{} : std::move(raw);
}

QString fileDigest(const QString& path, qint64 limit, quint32* crc = nullptr) {
    QCryptographicHash hash(QCryptographicHash::Sha256);
    if (crc) *crc = 0;
    if (!readLocalFile(path, limit, &hash, nullptr, nullptr, crc)) return {};
    return QString::fromLatin1(hash.result().toHex());
}
}

std::optional<QByteArray> readOptional(const QString& path, int limit) {
    return readLocalFile(path, limit, nullptr);
}

QString verifiedDigest(const QString& path, const FileStamp& expected, const QDeadlineTimer& deadline) {
    QCryptographicHash hash(QCryptographicHash::Sha256);
    if (!readLocalFile(path, expected.size, &hash, &expected, &deadline) || deadline.hasExpired())
        fail("Could not verify input", path);
    return QString::fromLatin1(hash.result().toHex());
}

QByteArray readRequired(const QString& path, int limit) {
    auto input = readOptional(path, limit);
    if (!input) fail("Expected a regular file", path);
    return std::move(*input);
}

void PinnedInputs::remember(const QString& path, const QString& digest, qint64 limit) {
    const auto it = pins.constFind(path);
    if (it == pins.cend()) pins.insert(path, {digest, limit});
    else if (it->digest != digest) fail("Evidence changed between reads", path);
}

std::optional<QByteArray> PinnedInputs::read(const QString& path, int limit) {
    auto data = readOptional(path, limit);
    remember(path, data ? sha256(*data) : QString{}, limit);
    return data;
}

QString PinnedInputs::digest(const QString& path, qint64 limit, quint32* crc) {
    const auto result = fileDigest(path, limit, crc);
    remember(path, result, limit);
    return result;
}

void PinnedInputs::recheck() const {
    for (auto it = pins.cbegin(); it != pins.cend(); ++it)
        if (it->digest != fileDigest(it.key(), it->limit)) fail("Evidence changed", it.key());
}
}
