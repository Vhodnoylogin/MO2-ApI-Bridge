#pragma once
#include <QJsonArray>
#include <QJsonObject>
#include <stdexcept>

namespace bridge::install {
// All installers and historical receipts must pass the same validation.
// Paths are relative, slash-separated archive members, never host paths.
struct SelectionError : std::invalid_argument {
    QString reason;
    qsizetype index;
    explicit SelectionError(const QString& code, qsizetype row = -1)
        : std::invalid_argument(code.toStdString()), reason(code), index(row) {}
};
QString member(QString value);
bool digestValid(const QString& value);
bool inDownloads(const QString& path, const QString& root);
QJsonArray mappings(const QJsonValue& value);
QJsonObject reversal(const QJsonObject& card, bool keep);
}
