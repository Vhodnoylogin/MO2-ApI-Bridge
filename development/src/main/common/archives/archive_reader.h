#pragma once
#include <QDeadlineTimer>
#include <QMap>
#include <QSet>
#include <QStringList>
#include <stdexcept>
#include "local_input.h"

namespace bridge::archives {
struct Entry {
    QString path;
    qint64 size;
    bool directory;
    bool operator==(const Entry&) const = default;
};
using Inventory = QList<Entry>;
using Selection = QMap<QString,QString>; // original member -> private relative output

// Shared by readers before any bytes are written. Names use the same
// slash and case conventions as the install mapping protocol.
inline void validate(const Inventory& entries) {
    if (entries.isEmpty() || entries.size() > 150000) throw std::invalid_argument("Archive inventory limit");
    QSet<QString> seen, files;
    for (const auto& file : entries) {
        const auto key = file.path.toLower();
        if (!research::validMember(file.path) || seen.contains(key) || file.size < 0)
            throw std::invalid_argument("Invalid or duplicate archive member");
        seen.insert(key);
        if (!file.directory) files.insert(key);
    }
    if (files.size() > 50000) throw std::invalid_argument("Archive file limit");
    for (const auto& key : seen)
        for (auto slash = key.indexOf('/'); slash >= 0; slash = key.indexOf('/',slash + 1))
            if (files.contains(key.left(slash))) throw std::invalid_argument("Archive member collision");
}

class Reader {
public:
    virtual ~Reader() = default;
    virtual const Inventory& entries() const = 0;
    virtual void extract(const Selection& files, const QString& directory) = 0;
};
}
