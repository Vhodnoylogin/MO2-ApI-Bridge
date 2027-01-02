#include "programs.h"
#include "request_values.h"
#include "window_info.h"
#include <QApplication>
#include <QDialog>
#include <QDialogButtonBox>
#include <QJsonDocument>
#include <QLabel>
#include <QLineEdit>
#include <QPlainTextEdit>
#include <QVBoxLayout>
#include <iostream>

using namespace bridge;

int main(int argc, char** argv) {
    QApplication app(argc, argv);
    if (argc != 2) return 1;
    const Catalog messages(QString::fromLocal8Bit(argv[1]));
    QDialog dialog;
    dialog.setModal(true);
    dialog.setWindowTitle("Test");
    QVBoxLayout layout(&dialog);
    QLabel label("<b>Привет</b> + <i>text</i>");
    QLineEdit edit("private value");
    QLabel hidden("hidden");
    hidden.hide();
    QPlainTextEdit log("log");
    log.setReadOnly(true);
    QDialogButtonBox buttons(QDialogButtonBox::Ok | QDialogButtonBox::Cancel);
    layout.addWidget(&label);
    layout.addWidget(&edit);
    layout.addWidget(&hidden);
    layout.addWidget(&log);
    layout.addWidget(&buttons);
    dialog.show();
    app.processEvents();
    if (windows::dialogsActive() != true) return 3;
    const auto status = windows::dialogs();
    std::cout << QJsonDocument(status).toJson(QJsonDocument::Compact).constData() << '\n';
    dialog.reject();
    if (windows::dialogsActive() != false || !windows::dialogs().value("dialogs").toArray().isEmpty()) return 2;
    std::string line;
    while (std::getline(std::cin, line)) {
        const auto object = QJsonDocument::fromJson(QByteArray::fromStdString(line)).object();
        QJsonObject result;
        try { result = input::runRequest(object, messages, 3600); }
        catch (const std::invalid_argument& e) { result = {{"error", e.what()}}; }
        std::cout << QJsonDocument(result).toJson(QJsonDocument::Compact).constData() << '\n';
    }
}
