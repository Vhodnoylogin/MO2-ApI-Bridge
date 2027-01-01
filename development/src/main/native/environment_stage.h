#pragma once
#include "environment_resources.h"
#include "guarded_file.h"
#include <vector>

namespace bridge::environment {
// The registry owns both ends. No caller-supplied source or output path is
// used for I/O. The lease outlives a failed cleanup and owns the retry state.
class StagedPlugins final {
    struct Item {
        Resource resource;
        QString destination, temporary;
        QString rewriteSha256;
        research::FileStamp source{}, copy{}, original{};
        std::unique_ptr<files::Guard> retained;
        void verifyOriginal() const;
        bool removed = false;
    };
    struct Folder {
        QString path;
        std::optional<research::DirectoryId> prior, current;
    };
    QString root;
    research::DirectoryId id{};
    QString backup;
    std::vector<Folder> folders;
    std::vector<Item> items;
    struct Transfer;
    std::shared_ptr<Transfer> transfer;
    bool published = false;
    research::LocalFolder directory() const;

public:
    StagedPlugins(const Layout& host, const Registry& registry, const QJsonArray& requested, qint64 budget);
    StagedPlugins(const StagedPlugins&) = delete;
    StagedPlugins& operator=(const StagedPlugins&) = delete;
    QJsonArray paths() const;
    void pin(QJsonArray& pins, int capacity) const;
    void prepare();
    void publish();
    bool hasDevBench() const { return !backup.isEmpty(); }
    void returnDevBench(qint64 gameStart, qint64 gameExit);
    void audit() const;
    void checkIdentities() const;
    void discard();
    void verifyReturn() const;
    QJsonArray receipt(bool restored) const;
};
}
