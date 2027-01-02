#pragma once
#include "deployment.h"
#include <QDeadlineTimer>

namespace vortex {
// The same rooted enumeration is repeated after parsing. Every proof pins file
// identity as well as length and both creation/write timestamps, including when
// a hardlink lets source and deployed file share one hash operation.
struct Entry {
    QString relative;
    FileStamp stamp;
    bool operator==(const Entry&) const = default;
};

struct Tree {
    QString path;
    DirectoryId identity{};
    bool exists = false;
    QMap<QString, Entry> files;
    bool operator==(const Tree&) const = default;
};

class Evidence {
    QDeadlineTimer deadline{300000};
    QMap<QString,Tree> trees;
    QMap<QString,QString> hashes;
    qsizetype count = 0;
    Tree scan(const QString& root, bool gameRoot);
    QSet<QString> gameRoots;
public:
    const Tree& read(const QString& root, bool gameRoot = false);
    QString hash(const Tree&, const Entry&);
    void verify();
};
}
