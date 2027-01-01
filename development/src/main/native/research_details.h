#pragma once
#include "catalog.h"
#include <QJsonObject>
#include <QJsonArray>
#include <QWidget>

class QComboBox;
class QPlainTextEdit;

namespace bridge {
// Findings link to the original manifest indexes. Keep the selection local
// to the view and never rewrite the report copied or returned to a client.
class FindingDetails final : public QWidget {
    Catalog messages;
    QComboBox* selector;
    QPlainTextEdit* text;
    QJsonArray models;
    bool partial = false;
    void describe(int index);
    QString provider(const QJsonObject& source) const;
public:
    FindingDetails(QWidget* parent, const Catalog& strings);
    void reset(const QString& fallback = {});
    void display(const QJsonObject& finding, const QJsonObject& profile, const QString& advice, const QString& query);
};
}
