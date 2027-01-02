#include "window_info.h"
#include <QApplication>
#include <QDialogButtonBox>
#include <QGroupBox>
#include <QJsonArray>
#include <QLabel>
#include <QMessageBox>
#include <QMetaEnum>
#include <QPlainTextEdit>
#include <QPushButton>
#include <QTextDocument>
#include <QTextEdit>
#include <QThread>
#include <QToolButton>
#include <windows.h>

namespace bridge::windows {
namespace {
class TextOnly final : public QTextDocument {
    QVariant loadResource(int, const QUrl&) override { return QByteArray(); }
};

QString displayText(QWidget* widget) {
    if (const auto* label = qobject_cast<QLabel*>(widget)) {
        const auto format = label->textFormat();
        const auto text = label->text();
        if (format == Qt::PlainText || (format == Qt::AutoText && !Qt::mightBeRichText(text))) return text;
        TextOnly plain;
        if (format == Qt::MarkdownText) plain.setMarkdown(text);
        else plain.setHtml(text);
        return plain.toPlainText().remove(QChar(0xfffc));
    }
    if (const auto* group = qobject_cast<QGroupBox*>(widget)) return group->title();
    if (const auto* log = qobject_cast<QTextEdit*>(widget); log && log->isReadOnly())
        return log->toPlainText().remove(QChar(0xfffc));
    if (const auto* plain = qobject_cast<QPlainTextEdit*>(widget); plain && plain->isReadOnly())
        return plain->toPlainText().remove(QChar(0xfffc));
    return {};
}

QJsonObject buttonInfo(QAbstractButton* item, QWidget* window) {
    QJsonValue role(QJsonValue::Null), standard(QJsonValue::Null);
    auto attach = [&](auto* box) {
        const auto action = box->buttonRole(item);
        const auto key = box->standardButton(item);
        if (action != box->InvalidRole)
            role = QMetaEnum::fromType<QMessageBox::ButtonRole>().valueToKey(int(action));
        if (key != box->NoButton)
            standard = QMetaEnum::fromType<QMessageBox::StandardButtons>().valueToKey(int(key));
    };
    if (auto* message = qobject_cast<QMessageBox*>(window)) attach(message);
    else if (auto* box = qobject_cast<QDialogButtonBox*>(item->parentWidget())) attach(box);
    return {{"className", item->metaObject()->className()}, {"objectName", item->objectName()},
        {"text", item->text()}, {"visible", true}, {"enabled", item->isEnabled()},
        {"role", role}, {"standardButton", standard}};
}

QJsonObject snapshot(QWidget* window, QWidget* active) {
    const auto handle = window->windowHandle() ? qint64(window->effectiveWinId()) : 0;
    QJsonArray texts, buttons;
    for (auto* widget : window->findChildren<QWidget*>()) {
        if (widget->window() != window || !widget->isVisible() || widget->visibleRegion().isEmpty()) continue;
        if (qobject_cast<QPushButton*>(widget) || qobject_cast<QToolButton*>(widget))
            buttons.append(buttonInfo(static_cast<QAbstractButton*>(widget), window));
        else {
            const auto text = displayText(widget).trimmed();
            if (!text.isEmpty()) texts.append(text);
        }
    }
    return {{"id", handle ? QJsonValue(handle) : QJsonValue::Null},
        {"className", window->metaObject()->className()}, {"objectName", window->objectName()},
        {"title", window->windowTitle()}, {"active", window == active}, {"text", texts}, {"buttons", buttons},
        {"modality", QMetaEnum::fromType<Qt::WindowModality>().valueToKey(window->windowModality())}};
}

QString title(HWND hwnd) {
    const int count = GetWindowTextLengthW(hwnd);
    if (count <= 0) return {};
    std::wstring text(size_t(qMin(count, 65535)) + 1, L'\0');
    const auto copied = GetWindowTextW(hwnd, text.data(), int(text.size()));
    return QString::fromWCharArray(text.c_str(), copied);
}

QString className(HWND hwnd) {
    wchar_t name[256]{};
    const auto count = GetClassNameW(hwnd, name, 256);
    return QString::fromWCharArray(name, count);
}
struct Children { int count = 0; QJsonArray buttons; };
struct Selection { quint32 pid; QJsonArray rows; };
BOOL CALLBACK child(HWND hwnd, LPARAM data) {
    auto& out = *reinterpret_cast<Children*>(data);
    ++out.count;
    const auto cls = className(hwnd);
    if (cls.startsWith("button", Qt::CaseInsensitive) || cls.startsWith("windowsforms10.button.", Qt::CaseInsensitive)) {
        const auto value = title(hwnd);
        if (!value.isEmpty()) out.buttons.append(QJsonObject{{"hwnd", qint64(hwnd)}, {"class", cls}, {"text", value}});
    }
    return TRUE;
}
BOOL CALLBACK top(HWND hwnd, LPARAM data) {
    auto& out = *reinterpret_cast<Selection*>(data);
    DWORD pid = 0;
    GetWindowThreadProcessId(hwnd, &pid);
    if (pid == out.pid) {
        Children controls;
        EnumChildWindows(hwnd, child, LPARAM(&controls));
        const auto cls = className(hwnd);
        QJsonObject row{{"hwnd", qint64(hwnd)}, {"title", title(hwnd)}, {"class", cls},
            {"visible", bool(IsWindowVisible(hwnd))}, {"children", controls.count}, {"buttons", controls.buttons}};
        if (!controls.count && cls.startsWith("Qt")) row.insert("qtWindow", true);
        GetWindowThreadProcessId(hwnd, &pid);
        if (pid == out.pid) out.rows.append(row);
    }
    return TRUE;
}
}

QJsonValue dialogsActive() {
    auto* app = qobject_cast<QApplication*>(QCoreApplication::instance());
    if (!app || app->thread() != QThread::currentThread()) return QJsonValue::Null;
    if (QApplication::activeModalWidget() || QApplication::activePopupWidget()) return true;
    for (auto* widget : QApplication::topLevelWidgets())
        if (widget->isWindow() && widget->isVisible() && widget->isModal()) return true;
    return false;
}

QJsonObject dialogs() {
    auto* app = qobject_cast<QApplication*>(QCoreApplication::instance());
    if (!app || app->thread() != QThread::currentThread())
        return {{"status", "unavailable"}, {"reason", app ? "wrong-thread" : "application-unavailable"}, {"dialogs", QJsonArray{}}};
    auto* active = QApplication::activeModalWidget();
    QJsonArray rows;
    for (auto* widget : QApplication::topLevelWidgets()) {
        if (widget->isWindow() && widget->isVisible() && widget->isModal()) {
            if (widget == active) rows.prepend(snapshot(widget, active));
            else rows.append(snapshot(widget, active));
        }
    }
    return {{"status", "ok"}, {"reason", QJsonValue::Null}, {"dialogs", rows}};
}

QJsonObject act(const QJsonObject& body, quintptr main, const std::function<bool(quint32)>& owns) {
    const auto id = body.value("hwnd");
    const auto number = id.isString() ? id.toString().toULongLong() : quint64(qMax(qint64(0), id.toInteger()));
    const auto hwnd = reinterpret_cast<HWND>(quintptr(number));
    auto require = [](bool ok, const char* error) { if (!ok) throw std::invalid_argument(error); };
    require(hwnd && main && GetAncestor(hwnd, GA_ROOT) == hwnd && IsWindow(hwnd), "Unknown top-level window");
    require(quintptr(hwnd) != main, "Use guarded target=mo2 for the MO2 main window");
    DWORD pid = 0;
    const auto thread = GetWindowThreadProcessId(hwnd, &pid);
    require(thread && pid && owns(pid), "Window does not belong to the retained launch or a local dialog");
    const auto text = title(hwnd);
    auto target = hwnd;
    const auto action = body.value("action");
    QJsonObject out{{"hwnd", qint64(hwnd)}, {"title", text}, {"did", action}};
    if (action == "click") {
        const auto name = body.value("button").toString().trimmed();
        require(!name.isEmpty(), "Expected a button caption");
        Children controls;
        EnumChildWindows(hwnd, child, LPARAM(&controls));
        for (const auto& item : std::as_const(controls.buttons)) {
            const auto caption = item.toObject().value("text").toString();
            if (caption.trimmed().compare(name, Qt::CaseInsensitive) &&
                QString(caption).remove('&').trimmed().compare(name, Qt::CaseInsensitive)) continue;
            require(target == hwnd, "Ambiguous button caption");
            target = HWND(item.toObject().value("hwnd").toInteger());
            out.insert("button", caption);
        }
        require(target != hwnd && IsChild(hwnd, target) && IsWindowEnabled(target) &&
                title(target) == out.value("button").toString(), "Button unavailable");
    } else require(action == "close", "Expected click or close");
    DWORD now = 0, childOwner = 0;
    require(owns(pid) && GetWindowThreadProcessId(hwnd, &now) == thread && now == pid &&
            GetWindowThreadProcessId(target, &childOwner) && childOwner == pid &&
            (target == hwnd || IsChild(hwnd, target)), "Window ownership changed");
    require(PostMessageW(target, action == "click" ? BM_CLICK : WM_CLOSE, 0, 0), "Window request failed");
    return out;
}

QJsonObject inspect(quint32 pid) {
    Selection selection{pid, {}};
    EnumWindows(top, LPARAM(&selection));
    return {{"pid", qint64(pid)}, {"windows", selection.rows}};
}
}
