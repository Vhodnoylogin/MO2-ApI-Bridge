#include "download_channel.h"
#include <QJsonDocument>
#include <QRegularExpression>
#include <Windows.h>
#include <cstring>

namespace bridge {
namespace {
constexpr size_t pageSize = 2048;
constexpr size_t headerSize = sizeof(LONG64);

quint32 crc32(QByteArrayView bytes) {
    quint32 value = ~0u;
    for (unsigned char byte : bytes) {
        value ^= byte;
        for (int i = 0; i < 8; ++i)
            value = (value >> 1) ^ (0xedb88320u & (0u - (value & 1)));
    }
    return ~value;
}

void wake(HANDLE event) {
    if (event) {
        SetEvent(event);
        CloseHandle(event);
    }
}
}

struct DownloadChannel::Impl {
    HANDLE mapping{}, changed{};
    LONG64* view{};
    qint64 birth{}, seq{};
    QString name, instance, boot;

    ~Impl() {
        if (view) {
            InterlockedExchange64(view, 0);
            UnmapViewOfFile(view);
        }
        wake(changed);
        if (mapping) CloseHandle(mapping);
    }

    bool send(QJsonObject row) {
        const auto next = row.value("seq").toInteger();
        if (!view || next < seq || !next) return false;
        row.insert("serverBootId", boot);
        row.insert("instanceId", instance);
        row.insert("birth", birth);
        row.insert("pid", static_cast<qint64>(GetCurrentProcessId()));
        const auto raw = QJsonDocument(row).toJson(QJsonDocument::Compact);
        if (raw.size() > qsizetype(pageSize - headerSize)) return false;
        HANDLE successor{};
        if (next != seq) {
            const auto key = (name + "." + boot + "." + QString::number(next) + ".changed").toStdWString();
            SetLastError(ERROR_SUCCESS);
            successor = CreateEventW(nullptr, TRUE, FALSE, key.c_str());
            if (!successor) return false;
            if (GetLastError() == ERROR_ALREADY_EXISTS) {
                CloseHandle(successor);
                return false;
            }
        }

        // The reader rejects a zero header or a mismatched CRC. Publish the
        // length and CRC together only after the payload is fully visible.
        const auto header = (quint64(crc32(raw)) << 32) | quint64(raw.size());
        InterlockedExchange64(view, 0);
        std::memcpy(view + 1, raw.constData(), static_cast<size_t>(raw.size()));
        InterlockedExchange64(view, static_cast<LONG64>(header));
        if (successor) {
            wake(changed);
            changed = successor;
        }
        seq = next;
        return true;
    }
};

DownloadChannel::DownloadChannel(QString instanceId, QString bootId) {
    if (!QRegularExpression("\\A[0-9a-f]{64}\\z").match(instanceId).hasMatch() ||
        !QRegularExpression("\\A[0-9a-f]{32}\\z").match(bootId).hasMatch()) return;
    FILETIME start, exit, kernel, user;
    if (!GetProcessTimes(GetCurrentProcess(), &start, &exit, &kernel, &user)) return;
    auto channel = std::make_unique<Impl>();
    channel->birth = (qint64(start.dwHighDateTime) << 32) | start.dwLowDateTime;
    channel->name = QStringLiteral("Local\\MO2Bridge.Downloads.1.%1.%2")
                        .arg(GetCurrentProcessId()).arg(channel->birth);
    channel->instance = std::move(instanceId);
    channel->boot = std::move(bootId);
    const auto name = channel->name.toStdWString();
    SetLastError(ERROR_SUCCESS);
    channel->mapping = CreateFileMappingW(INVALID_HANDLE_VALUE, nullptr, PAGE_READWRITE,
                                         0, pageSize, name.c_str());
    if (!channel->mapping || GetLastError() == ERROR_ALREADY_EXISTS) return;
    channel->view = static_cast<LONG64*>(MapViewOfFile(channel->mapping, FILE_MAP_WRITE,
                                                       0, 0, pageSize));
    if (channel->view) impl = std::move(channel);
}

DownloadChannel::~DownloadChannel() = default;
qint64 DownloadChannel::birth() const { return impl ? impl->birth : 0; }
qint64 DownloadChannel::now() { return static_cast<qint64>(GetTickCount64()); }

bool DownloadChannel::publish(QJsonObject row) {
    if (impl && impl->send(std::move(row))) return true;
    impl.reset(); // Invalidate any older idle observation on failure.
    return false;
}
}
