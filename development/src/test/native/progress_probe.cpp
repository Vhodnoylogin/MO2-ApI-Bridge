#include "install_progress.h"
#include <QInputDialog>
#include <QMainWindow>
#include <QMessageBox>
#include <iostream>

// Stand-in with the relevant shape of MO2 2.5.2's notification.
// It runs only with Qt's offscreen platform.
class MessageDialog final : public QDialog {
    Q_OBJECT
public:
    MessageDialog(QWidget* owner, const QString& text) : QDialog(owner) {
        setObjectName("MessageDialog");
        setWindowFlags(Qt::Tool | Qt::FramelessWindowHint | Qt::WindowStaysOnTopHint);
        setFocusPolicy(Qt::NoFocus);
        setAttribute(Qt::WA_ShowWithoutActivating);
        auto* label = new QLabel(text,this);
        label->setObjectName("message");
        label->setTextFormat(Qt::RichText);
    }
};

namespace {
#define check(condition) do { if (!(condition)) throw std::runtime_error("Check failed at " + std::to_string(__LINE__)); } while (0)

void visible(QDialog& dialog) {
    const auto policy = dialog.focusPolicy();
    const auto flags = dialog.windowFlags();
    const bool activate = !dialog.testAttribute(Qt::WA_ShowWithoutActivating);
    dialog.show();
    check(dialog.isVisible() && !dialog.testAttribute(Qt::WA_DontShowOnScreen));
    check(dialog.windowFlags() == flags && dialog.focusPolicy() == policy);
    check(activate == !dialog.testAttribute(Qt::WA_ShowWithoutActivating));
    dialog.hide();
}

void setup(QProgressDialog& progress) {
    progress.setWindowModality(Qt::WindowModal);
    progress.setFixedSize(600,100);
    progress.setAutoReset(false);
}

void checkDialogs() {
    QMainWindow owner, other;
    owner.winId();
    const auto original = owner.windowHandle()->flags();
    QJsonObject plan;
    {
        bridge::install::Progress guard(&owner,plan);
        QProgressDialog before(&owner);
        setup(before);
        visible(before);
        MessageDialog early(&owner,"Installation successful");
        visible(early);
        check(plan.isEmpty());

        plan.insert("selectionPrepared",true);
        QMessageBox failure(QMessageBox::Critical,"Install","Extraction failed",QMessageBox::Ok,&owner);
        visible(failure);
        QMessageBox question(QMessageBox::Question,"Install","Configure now?",QMessageBox::Yes | QMessageBox::No,&owner);
        visible(question);
        QInputDialog password(&owner);
        password.setTextEchoMode(QLineEdit::Password);
        visible(password);
        MessageDialog warning(&owner,"Installation failed");
        visible(warning);
        MessageDialog foreign(&other,"Installation successful");
        visible(foreign);
        QProgressDialog wrongOwner(&other), named(&owner), ordinary(&owner);
        setup(wrongOwner);
        setup(named);
        named.setWindowTitle("Unrelated download");
        visible(wrongOwner);
        visible(named);
        visible(ordinary);
        check(plan.size() == 1);

        QProgressDialog selected(&owner), another(&owner);
        setup(selected);
        setup(another);
        selected.show();
        check(plan.value("progressWindowSuppressed") == true && selected.testAttribute(Qt::WA_DontShowOnScreen));
        selected.hide();
        visible(another);

        MessageDialog notice(&owner,"<span>Installation</span> successful ");
        notice.show();
        check(plan.value("successNoticeSuppressed") == true && notice.testAttribute(Qt::WA_DontShowOnScreen));
        check(plan.value("activationGuard") == true);
        check(owner.windowHandle()->flags().testFlag(Qt::WindowDoesNotAcceptFocus));
        visible(failure);
    }
    check(owner.windowHandle()->flags() == original);
    QProgressDialog manual(&owner);
    setup(manual);
    visible(manual);
    MessageDialog normal(&owner,"Installation successful");
    visible(normal);
}
}

int main(int argc, char** argv) {
    QApplication app(argc,argv);
    try {
        check(QGuiApplication::platformName()=="offscreen");
        checkDialogs();
        std::cout << "Install progress and success scoped. Errors, questions, password and other dialogs unaffected.\n";
        return 0;
    } catch (const std::exception& error) {
        std::cerr << error.what() << '\n';
        return 1;
    }
}
#include "progress_probe.moc"
