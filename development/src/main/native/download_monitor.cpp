#include "download_monitor.h"
#include <imoinfo.h>
#include <idownloadmanager.h>
#include <QAbstractProxyModel>
#include <QCoreApplication>
#include <QDateTime>
#include <QTreeView>
#include <Windows.h>

namespace bridge {
namespace {
using Field = int DownloadCounts::*;
QHash<QString, Field> labels() {
    QHash<QString, Field> table;
    auto add = [&](const char* key, Field field) {
        const auto label = QCoreApplication::translate("DownloadList", key);
        if (table.contains(label) && table.value(label) != field) field = &DownloadCounts::unknown;
        table.insert(label, field);
    };
    for (auto key : {"Started", "Pausing", "Canceling", "Fetching Info"})
        add(key, &DownloadCounts::active);
    add("Pending", &DownloadCounts::pending);
    add("Paused", &DownloadCounts::paused);
    for (auto key : {"Error", "Canceled"}) add(key, &DownloadCounts::failed);
    for (auto key : {"Downloaded", "Installed", "Uninstalled"}) add(key, nullptr);
    // DOWNLOADING and NOFETCH are represented by a delegate, with no display text.
    table.insert(QString(), &DownloadCounts::active);
    return table;
}

qint64 ticks(FILETIME time) {
    return (qint64(time.dwHighDateTime) << 32) | time.dwLowDateTime;
}

QString pauseIdentity(MOBase::IOrganizer& host, const QAbstractItemModel& model,
                      int index, qint64 birth) {
    if (!birth || !host.downloadManager()) return {};
    const auto path = QDir::fromNativeSeparators(host.downloadManager()->downloadPath(index));
    const QFileInfo file(path);
    const auto root = QDir(host.downloadsPath()).canonicalPath();
    if (root.isEmpty() || root.startsWith("//") || !file.isAbsolute() ||
        file.dir().canonicalPath().compare(root, Qt::CaseInsensitive) ||
        file.fileName().contains(':') || file.fileName().isEmpty()) return {};
    const auto stamp = model.index(index, 3).data().toDateTime();
    if (!stamp.isValid()) return {};
    const auto partial = QDir::toNativeSeparators(path + ".unfinished");
    HANDLE handle = CreateFileW(reinterpret_cast<LPCWSTR>(partial.utf16()), FILE_READ_ATTRIBUTES,
                                FILE_SHARE_READ | FILE_SHARE_WRITE | FILE_SHARE_DELETE, nullptr,
                                OPEN_EXISTING, FILE_FLAG_OPEN_REPARSE_POINT, nullptr);
    if (handle == INVALID_HANDLE_VALUE) return {};
    BY_HANDLE_FILE_INFORMATION info{};
    const bool valid = GetFileType(handle) == FILE_TYPE_DISK &&
                       GetFileInformationByHandle(handle, &info);
    CloseHandle(handle);
    const auto created = ticks(info.ftCreationTime), modified = ticks(info.ftLastWriteTime);
    if (!valid || (info.dwFileAttributes & (FILE_ATTRIBUTE_REPARSE_POINT | FILE_ATTRIBUTE_DIRECTORY)) ||
        info.nFileSizeLow || info.nFileSizeHigh || info.nNumberOfLinks != 1 ||
        !(info.nFileIndexLow || info.nFileIndexHigh) || created <= 0 || modified <= 0 ||
        qMax(created, modified) >= birth ||
        created / 10000 - 11644473600000LL != stamp.toMSecsSinceEpoch()) return {};

    WIN32_FILE_ATTRIBUTE_DATA final{};
    if (GetFileAttributesExW(reinterpret_cast<LPCWSTR>(path.utf16()), GetFileExInfoStandard, &final)) {
        if ((final.dwFileAttributes & (FILE_ATTRIBUTE_REPARSE_POINT | FILE_ATTRIBUTE_DIRECTORY)) ||
            ticks(final.ftCreationTime) / 10000 == created / 10000) return {};
    } else if (GetLastError() != ERROR_FILE_NOT_FOUND) return {};
    return QStringLiteral("%1:%2:%3:%4:%5:").arg(info.dwVolumeSerialNumber)
        .arg(info.nFileIndexHigh).arg(info.nFileIndexLow).arg(created).arg(modified) + partial.toLower();
}
}

QAbstractItemModel* downloadModel(QMainWindow* window, const QString& version) {
    if (!window || (version != "2.5.2" && version != "2.5.2.0") ||
        qstrcmp(window->metaObject()->className(), "MainWindow")) return nullptr;
    auto views = window->findChildren<QTreeView*>("downloadView");
    if (views.size() != 1 || qstrcmp(views[0]->metaObject()->className(), "DownloadListView"))
        return nullptr;
    auto model = views[0]->model();
    for (int i = 0; i < 8; ++i) {
        auto proxy = qobject_cast<QAbstractProxyModel*>(model);
        if (!proxy) break;
        model = proxy->sourceModel();
    }
    return model && !qstrcmp(model->metaObject()->className(), "DownloadList") &&
        model->columnCount() == 8 ? model : nullptr;
}

DownloadCounts DownloadRows::scan(const QAbstractItemModel& model, const Identity& pauseKey) {
    const auto states = labels();
    DownloadCounts counts;
    QSet<QString> allowed, seen;
    const auto size = model.rowCount();
    lastLabels.resize(size);
    for (int i = 0; i < size; ++i) {
        lastLabels[i] = model.index(i, 1).data().toString();
        auto field = states.value(lastLabels[i], &DownloadCounts::unknown);
        if (field) ++(counts.*field);
        if (field != &DownloadCounts::paused || (initial && initial->isEmpty())) continue;
        const auto key = pauseKey(i);
        if (key.isEmpty() || (initial && !initial->contains(key))) continue;
        if (seen.contains(key)) allowed.remove(key);
        else {
            allowed.insert(key);
            seen.insert(key);
        }
    }
    initial = std::move(allowed);
    counts.preexistingPaused = static_cast<int>(initial->size());
    counts.paused -= counts.preexistingPaused;
    return counts;
}

bool DownloadRows::differs(const QAbstractItemModel& model, int first, int last) const {
    // Progress notifications cover every column. Leave unchanged rows to the
    // regular heartbeat, but never defer a change in transfer state.
    if (first < 0 || last < first || last >= lastLabels.size() ||
        model.rowCount() != lastLabels.size()) return true;
    for (int i = first; i <= last; ++i)
        if (lastLabels[i] != model.index(i, 1).data().toString()) return true;
    return false;
}

DownloadMonitor::DownloadMonitor(MOBase::IOrganizer& host, QMainWindow* main, QString instance,
                                 QString boot, QObject* parent, std::function<void(const QJsonObject&)> callback)
    : QObject(parent), organizer(host), window(main), channel(std::move(instance), std::move(boot)),
      changed(std::move(callback)) {
    connect(&heartbeat, &QTimer::timeout, this, &DownloadMonitor::refresh);
    refresh();
    heartbeat.start(1000);
}

void DownloadMonitor::connectModel(QAbstractItemModel* model) {
    if (source) {
        disconnect(source, nullptr, this, nullptr);
        rows.invalidate();
    }
    source = model;
    resetting = false;
    connect(model, &QObject::destroyed, this, [this] {
        rows.invalidate();
        observe({.unknown=1});
    });
    connect(model, &QAbstractItemModel::modelAboutToBeReset, this, [this] {
        resetting = true;
        observe({.resetting=true});
    });
    connect(model, &QAbstractItemModel::modelReset, this, [this] {
        resetting = false;
        refresh();
    });
    connect(model, &QAbstractItemModel::dataChanged, this,
            [this](const QModelIndex& first, const QModelIndex& last) {
        if (!resetting && source && rows.differs(*source, first.row(), last.row())) refresh();
    });
    connect(model, &QAbstractItemModel::rowsInserted, this, &DownloadMonitor::refresh);
    connect(model, &QAbstractItemModel::rowsRemoved, this, &DownloadMonitor::refresh);
}

void DownloadMonitor::refresh() {
    try {
        auto model = downloadModel(window, organizer.appVersion().canonicalString());
        if (!model) {
            rows.invalidate();
            return observe({.unknown=1});
        }
        if (source != model) connectModel(model);
        if (resetting) return observe({.resetting=true});
        observe(rows.scan(*model, [&](int i) {
            return pauseIdentity(organizer, *model, i, channel.birth());
        }));
    } catch (...) {
        rows.invalidate();
        observe({.unknown=1});
    }
}

void DownloadMonitor::observe(DownloadCounts counts) {
    const auto now = channel.now();
    QMutexLocker guard(&lock);
    const bool transition = state.update(counts, now);
    const auto row = state.snapshot(now);
    channel.publish(row);
    guard.unlock();
    if (transition && changed) changed(snapshot());
}

QJsonObject DownloadMonitor::snapshot() const {
    QMutexLocker guard(&lock);
    auto status = state.snapshot(channel.now());
    if (!channel.birth()) {
        status.insert("state", "unknown");
        status.insert("closeBlocked", true);
        status.insert("reason", "unavailable");
    }
    return status.contains("seq") ? channel.identify(status) : status;
}
}
