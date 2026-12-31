#pragma once
#include <QJsonObject>
#include <optional>
#include <functional>

namespace research {
// Views borrow the input for the duration of a callback. Keeping the line
// ending separate lets the test profile writer preserve every original byte.
struct OrderLine {
    QStringView text, ending, marker, name;
    bool valid;
};
bool validOrderName(QStringView name, bool plugin);
void visitOrder(const QString& name, QStringView source, const std::function<void(OrderLine)>& visit);

// A document can be missing or partial even though its file was read correctly.
QJsonObject savedDocument(const QString& name, const std::optional<QByteArray>& raw);
}
