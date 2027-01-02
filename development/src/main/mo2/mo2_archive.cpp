#include "mo2_archive.h"
#include "host_files.h"
#include "guarded_file.h"
#include <QCoreApplication>
#include <QDir>
#include <QLibrary>
#include <vector>
#include <mo-archive-sdk/src/archive.h>

namespace bridge::install {
namespace {
[[noreturn]] void refused() { throw std::invalid_argument("MO2 archive reader refused the input"); }

struct Module {
    QString path;
    disk::ReadLock lock;
    QLibrary library;
    Module(const QString& name, const QString& sha, const QDeadlineTimer& deadline)
        : path(QDir::toNativeSeparators(QCoreApplication::applicationDirPath()+"/dlls/"+name)),
          lock(path), library(path) {
        if (lock.missing() || research::verifiedDigest(path,files::stamp(path),deadline) != sha ||
            !library.load()) throw std::runtime_error("MO2 archive components missing or incompatible");
    }
};

class Mo2ArchiveReader final : public archives::Reader {
    Module codec, wrapper;
    archives::Inventory inventory;
    bool challenged = false;
    std::unique_ptr<::Archive> archive;
    QDeadlineTimer deadline;
public:
    Mo2ArchiveReader(const QString& path, const QDeadlineTimer& timer)
        : codec("7z.dll","2be7e4542024f072906b5cca56b06131ca07105d4c01a6b9dac1b006e47bdec5",timer),
          wrapper("archive.dll","ed24c0e0817cf91d9866153d8ddfeeff00b9a93666dd59b8b97e61823c7aecd7",timer),
          inventory(inspectProperties(path,timer)), deadline(timer) {
        archives::validate(inventory);
        const auto create = reinterpret_cast<decltype(&CreateArchive)>(wrapper.library.resolve(
            "?CreateArchive@@YA?AV?$unique_ptr@VArchive@@U?$default_delete@VArchive@@@std@@@std@@XZ"));
        if (!create || timer.hasExpired()) refused();
        archive = create();
        if (!archive || !archive->isValid() ||
            !archive->open(path.toStdWString(),[this]{ challenged = true; return std::wstring{}; }) ||
            challenged || timer.hasExpired()) refused();
        const auto& list = archive->getFileList();
        if (list.size() != size_t(inventory.size())) refused();
        for (qsizetype i=0;i<inventory.size();++i) {
            auto* item = list[i];
            const auto& expected = inventory.at(i);
            if (!item || QString::fromStdWString(item->getArchiveFilePath()).replace('\\','/') != expected.path ||
                item->isDirectory() != expected.directory || item->getSize() != quint64(expected.size)) refused();
        }
    }
    const archives::Inventory& entries() const override { return inventory; }
    void extract(const archives::Selection& selection, const QString& directory) override {
        if (selection.isEmpty() || deadline.hasExpired()) refused();
        const auto& files = archive->getFileList();
        qsizetype selected = 0;
        for (qsizetype i=0;i<inventory.size();++i) {
            auto* item = files[i];
            item->clearOutputFilePaths();
            auto output = selection.constFind(inventory[i].path);
            if (output == selection.cend()) continue;
            if (inventory[i].directory || !research::validPart(*output)) refused();
            item->addOutputFilePath(output->toStdWString());
            ++selected;
        }
        if (selected != selection.size()) refused();
        bool error = false;
        const auto progress = [&](auto,auto,auto) { if (deadline.hasExpired()) archive->cancel(); };
        if (!archive->extract(directory.toStdWString(),progress,nullptr,[&](const auto&){error=true;}) ||
            challenged || error || deadline.hasExpired()) refused();
    }
};
}
std::unique_ptr<archives::Reader> openArchive(const QString& path, const QDeadlineTimer& deadline) {
    return std::make_unique<Mo2ArchiveReader>(path,deadline);
}
}
