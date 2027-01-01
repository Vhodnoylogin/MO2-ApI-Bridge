#pragma once
#include <QJsonObject>
#include <QSet>
#include <QStringList>

namespace bridge::order {
struct Edit {
    QByteArray bytes;
    QStringList missing, changed;
};
// Retain the original file, including BOM, line endings and undecodable data.
// Only the leading ASCII marker may change.
class Markers {
    QByteArray contents;
    struct Line { qsizetype begin, size; QString key; bool active; };
    QList<Line> lines;
public:
    explicit Markers(QByteArray input);
    QJsonValue activation(const QStringList& known) const;
    Edit update(const QJsonObject& wanted) const;
    const QByteArray& bytes() const { return contents; }
};
}
