#pragma once
#include "research_api.h"
#include <QDialog>
#include <QElapsedTimer>
#include <QTimer>

class QLabel;
class QLineEdit;
class QComboBox;
class QProgressBar;
class QTreeWidget;
class QPlainTextEdit;
class QPushButton;

namespace bridge {
class ProfileAnalysis final : public QDialog {
public:
    using Service = std::function<ResearchApi*()>;
    ProfileAnalysis(QWidget* main, Catalog messages, Service service, std::function<QString()> profile);
    void start();
private:
    const Catalog messages;
    const Service service;
    const std::function<QString()> profile;
    QPointer<ResearchApi> owner;
    QString job;
    QTimer timer;
    QElapsedTimer elapsed;
    QJsonObject report;
    QJsonArray rows;
    QHash<qsizetype, QString> searchCache;
    QLabel *identity, *status, *count;
    QLineEdit* search;
    QComboBox* level;
    QProgressBar* progress;
    QTreeWidget* table;
    QPlainTextEdit* details;
    QPushButton *copy, *action;
    void finish(const QString& message);
    void poll();
    void cancel();
    void failed(const std::exception& error);
    void showReport(const QJsonObject& result);
    void filter();
    void describe();
};
}
