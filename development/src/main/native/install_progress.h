#pragma once
#include <QApplication>
#include <QJsonObject>
#include <QLabel>
#include <QPointer>
#include <QProgressDialog>
#include <QTextDocumentFragment>
#include <QWindow>

namespace bridge::install {
// MO2 2.5.2 has two separate activation paths during a successful install.
// Match only its progress dialog and the exact translated success notice,
// after the one-shot selection has been accepted. A prompt, warning, password
// or error dialog is never hidden, rejected or answered by this filter.
class Progress final : public QObject {
    QWidget* owner;
    QJsonObject& receipt;
    QPointer<QProgressDialog> recognized;
    QPointer<QWindow> guarded;

    bool successNotice(const QDialog& dialog) const {
        if (dialog.parentWidget() != owner || dialog.isModal() ||
            QByteArrayView(dialog.metaObject()->className()) != "MessageDialog" ||
            dialog.objectName() != "MessageDialog" || dialog.windowType() != Qt::Tool ||
            !dialog.windowFlags().testFlag(Qt::WindowStaysOnTopHint) ||
            !dialog.windowFlags().testFlag(Qt::FramelessWindowHint) ||
            dialog.focusPolicy() != Qt::NoFocus || !dialog.testAttribute(Qt::WA_ShowWithoutActivating)) return false;
        const auto* label = dialog.findChild<QLabel*>("message",Qt::FindDirectChildrenOnly);
        if (!label || label->textFormat() != Qt::RichText) return false;
        const auto expected = QCoreApplication::translate("OrganizerCore","Installation successful");
        return QTextDocumentFragment::fromHtml(label->text()).toPlainText().simplified() == expected.simplified();
    }

    void quietSuccess(QDialog& dialog) {
        dialog.setAttribute(Qt::WA_DontShowOnScreen);
        receipt.insert("successNoticeSuppressed",true);
        // MO2 also explicitly calls reference->activateWindow() immediately
        // after show(). Suppress that request on this owner only, and restore
        // the flag when installMod returns. Never take focus back from someone.
        auto* window = owner->windowHandle();
        if (!window || window->isActive() || window->flags().testFlag(Qt::WindowDoesNotAcceptFocus)) return;
        guarded = window;
        window->setFlag(Qt::WindowDoesNotAcceptFocus,true);
        receipt.insert("activationGuard",true);
    }
public:
    Progress(QWidget* parent, QJsonObject& record) : owner(parent), receipt(record) {
        qApp->installEventFilter(this);
    }
    ~Progress() override {
        qApp->removeEventFilter(this);
        if (guarded) guarded->setFlag(Qt::WindowDoesNotAcceptFocus,false);
    }
    bool eventFilter(QObject* object, QEvent* event) override {
        if (event->type() != QEvent::Polish && event->type() != QEvent::Show) return false;
        if (receipt.value("selectionPrepared") != true) return false;
        if (auto* dialog = qobject_cast<QDialog*>(object); dialog && successNotice(*dialog)) {
            quietSuccess(*dialog);
            return false;
        }
        auto* progress = qobject_cast<QProgressDialog*>(object);
        if (!progress || progress->metaObject() != &QProgressDialog::staticMetaObject ||
            progress->parentWidget() != owner || progress->autoReset() ||
            progress->minimumSize() != QSize(600,100) || progress->maximumSize() != progress->minimumSize() ||
            progress->windowModality() != Qt::WindowModal || !progress->windowTitle().isEmpty() ||
            (recognized && recognized != progress)) return false;
        recognized = progress;
        progress->setAttribute(Qt::WA_ShowWithoutActivating);
        progress->setAttribute(Qt::WA_DontShowOnScreen);
        receipt.insert("progressWindowSuppressed",true);
        return false;
    }
};
}
