#include "environment_input.h"
#include <array>
#include <cstring>
#include <windows.h>
#include <winioctl.h>

namespace bridge::environment {
namespace {
// Examine the leaf itself. Opening the resolved path first could contact a
// network share, or accept a different link chain ending at the same file.
class Leaf {
    research::LocalFolder parent;
    HANDLE handle = INVALID_HANDLE_VALUE;
public:
    explicit Leaf(const QString& path) : parent(path.section('\\', 0, -2)) {
        require(parent.exists(), "Missing parent of environment entry");
        handle = CreateFileW(reinterpret_cast<LPCWSTR>(("\\\\?\\" + path).utf16()), FILE_READ_ATTRIBUTES,
            FILE_SHARE_READ | FILE_SHARE_WRITE, nullptr, OPEN_EXISTING,
            FILE_FLAG_OPEN_REPARSE_POINT | FILE_FLAG_BACKUP_SEMANTICS, nullptr);
        require(handle != INVALID_HANDLE_VALUE, "Cannot inspect environment entry");
    }
    ~Leaf() { CloseHandle(handle); }
    Leaf(const Leaf&) = delete;
    Leaf& operator=(const Leaf&) = delete;
    BY_HANDLE_FILE_INFORMATION info() const {
        BY_HANDLE_FILE_INFORMATION facts{};
        require(GetFileInformationByHandle(handle, &facts) && GetFileType(handle) == FILE_TYPE_DISK,
                "Cannot verify environment entry");
        return facts;
    }
    QString destination(const QString& mode) const {
        std::array<BYTE, MAXIMUM_REPARSE_DATA_BUFFER_SIZE> record;
        DWORD n = 0, tag = 0, flags = 0;
        WORD begin = 0, size = 0;
        require(DeviceIoControl(handle, FSCTL_GET_REPARSE_POINT, nullptr, 0, record.data(), DWORD(record.size()),
                                &n, nullptr) && n >= 16, "Unreadable manager link");
        std::memcpy(&tag, record.data(), sizeof tag);
        std::memcpy(&begin, record.data() + 8, sizeof begin);
        std::memcpy(&size, record.data() + 10, sizeof size);
        const bool symlink = tag == IO_REPARSE_TAG_SYMLINK;
        require(symlink ? (mode == "symlink" && n >= 20) :
                         (tag == IO_REPARSE_TAG_MOUNT_POINT && mode == "junction"), "Unexpected manager link type");
        if (symlink) std::memcpy(&flags, record.data() + 16, sizeof flags);
        const auto offset = (symlink ? 20U : 16U) + begin;
        require(!flags && size && !(size % 2) && !(begin % 2) && offset + size <= n, "Invalid manager link");
        QString raw(size / 2, Qt::Uninitialized);
        std::memcpy(raw.data(), record.data() + offset, size);
        if (raw.startsWith("\\??\\")) raw.remove(0, 4);
        return key(raw);
    }
};
}

quint32 linkCount(const QString& path) {
    const auto info = Leaf(path).info();
    require(!(info.dwFileAttributes & (FILE_ATTRIBUTE_REPARSE_POINT | FILE_ATTRIBUTE_DIRECTORY)),
            "Expected a physical file");
    return info.nNumberOfLinks;
}
void requireLink(const QString& link, const QString& target, const QString& mode) {
    const Leaf leaf(link), source(target);
    const auto entry = leaf.info(), wanted = source.info();
    require(!(wanted.dwFileAttributes & FILE_ATTRIBUTE_REPARSE_POINT) &&
            !((wanted.dwFileAttributes ^ entry.dwFileAttributes) & FILE_ATTRIBUTE_DIRECTORY),
            "Unexpected manager link source");
    if (mode == "hardlink") {
        require(!(entry.dwFileAttributes & (FILE_ATTRIBUTE_REPARSE_POINT | FILE_ATTRIBUTE_DIRECTORY)) &&
                key(link) != key(target) && entry.nNumberOfLinks > 1 &&
                entry.dwVolumeSerialNumber == wanted.dwVolumeSerialNumber && entry.nFileIndexHigh == wanted.nFileIndexHigh &&
                entry.nFileIndexLow == wanted.nFileIndexLow, "Hard link does not match its recorded source");
    } else {
        require(entry.dwFileAttributes & FILE_ATTRIBUTE_REPARSE_POINT, "Expected a declared manager link");
        require(leaf.destination(mode) == key(target), "Manager link does not match its recorded source");
    }
}
}
