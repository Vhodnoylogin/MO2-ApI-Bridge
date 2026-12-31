#include "download_monitor.h"
#include <QCoreApplication>
#include <QStandardItemModel>
#include <QTranslator>

namespace {
class Collision : public QTranslator {
    QString translate(const char* context, const char* text, const char*, int) const override {
        if (!qstrcmp(context, "DownloadList") && !qstrcmp(text, "Started"))
            return "Downloaded";
        return {};
    }
};

class CountingList : public QStandardItemModel {
public:
    using QStandardItemModel::QStandardItemModel;
    mutable int reads = 0;
    QVariant data(const QModelIndex& index, int role) const override {
        if (index.column() == 1 && role == Qt::DisplayRole) ++reads;
        return QStandardItemModel::data(index, role);
    }
};
}

int main(int argc, char** argv) {
    QCoreApplication app(argc, argv);
    using namespace bridge;
    CountingList model(2, 8);
    auto set = [&](int i, const QString& label) { model.setData(model.index(i, 1), label); };
    auto key = [](int) { return QStringLiteral("same untouched empty file"); };
    DownloadRows rows;
    set(0, "Paused");
    set(1, "Installed");
    if (rows.scan(model, key) != DownloadCounts{.preexistingPaused=1}) return 1;
    set(0, "Started");
    if (!rows.differs(model, 0, 0) || rows.scan(model, key) != DownloadCounts{.active=1}) return 2;
    set(0, "Paused");
    if (rows.scan(model, key) != DownloadCounts{.paused=1}) return 3;
    set(1, "Paused");
    DownloadRows duplicate;
    if (duplicate.scan(model, key) != DownloadCounts{.paused=2}) return 4;
    set(1, "");
    if (duplicate.scan(model, key) != DownloadCounts{.active=1, .paused=1}) return 5;
    set(0, "Pending");
    set(1, "Fetching Info");
    if (rows.scan(model, key) != DownloadCounts{.active=1, .pending=1}) return 6;
    set(0, "Error");
    set(1, "Canceled");
    if (rows.scan(model, key) != DownloadCounts{.failed=2}) return 7;
    set(0, "Downloaded");
    set(1, "Uninstalled");
    if (rows.scan(model, key) != DownloadCounts{}) return 8;
    Collision translator;
    app.installTranslator(&translator);
    if (rows.scan(model, key) != DownloadCounts{.unknown=1}) return 9;
    app.removeTranslator(&translator);
    set(1, "Unrecognized");
    if (rows.scan(model, key) != DownloadCounts{.unknown=1}) return 10;
    model.setRowCount(1200);
    for (int i = 1; i < 1200; ++i) set(i, "Downloaded");
    if (!rows.differs(model, 0, 0) || rows.scan(model, key) != DownloadCounts{}) return 11;
    model.reads = 0;
    if (rows.differs(model, 308, 308) || model.reads != 1) return 12;
    if (!rows.differs(model, -1, 0) || !rows.differs(model, 0, 1200)) return 13;
    set(308, "Pausing");
    if (!rows.differs(model, 308, 308) || rows.scan(model, key) != DownloadCounts{.active=1}) return 14;
}
